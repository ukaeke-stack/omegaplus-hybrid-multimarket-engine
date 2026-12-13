import pytest
from datetime import datetime, timezone
from omegaplus_engine.evaluation.market_orchestration import orchestrate_fixture_markets

FIXTURE = {"fixture_id": "fx-1", "home_team": "A", "away_team": "B", "competition": "League"}
CONTRACTS = {
    "match_winner": {"home": "home_win", "draw": "draw", "away": "away_win"},
    "over_2_5": {"over": "over_2_5", "under": "under_2_5"},
}
REPORTS = {
    "match_winner": {"readiness_status": "shadow_candidate", "production_approved": False},
    "over_2_5": {"readiness_status": "research_only", "production_approved": False},
}
PREDICTOR = {"probabilities": {"home_win": 0.5, "draw": 0.25, "away_win": 0.25,
    "over_2_5": 0.6, "under_2_5": 0.4}, "metadata": {"model": "hybrid"}}
WHEN = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)

def test_emits_only_shadow_candidate_markets():
    result = orchestrate_fixture_markets(fixture=FIXTURE, generated_at_utc=WHEN,
        predictor_result=PREDICTOR, market_contracts=CONTRACTS, readiness_reports=REPORTS)
    assert list(result["forecasts"]) == ["match_winner"]
    assert result["withheld_markets"]["over_2_5"] == "research_only"
    assert result["production_approved"] is False

def test_applies_market_specific_calibrator():
    result = orchestrate_fixture_markets(fixture=FIXTURE, generated_at_utc=WHEN,
        predictor_result=PREDICTOR, market_contracts={"match_winner": CONTRACTS["match_winner"]},
        readiness_reports={"match_winner": REPORTS["match_winner"]},
        calibrators={"match_winner": lambda values: [0.6, 0.2, 0.2]})
    forecast = result["forecasts"]["match_winner"]
    assert forecast["calibration_applied"] is True
    assert forecast["probabilities"]["home"] == pytest.approx(0.6)

def test_missing_readiness_report_withholds_market():
    result = orchestrate_fixture_markets(fixture=FIXTURE, generated_at_utc=WHEN,
        predictor_result=PREDICTOR, market_contracts={"over_2_5": CONTRACTS["over_2_5"]},
        readiness_reports={})
    assert result["bundle_status"] == "no_eligible_markets"
    assert result["withheld_markets"]["over_2_5"] == "missing readiness report"

def test_rejects_non_normalized_market_contract():
    bad = {"probabilities": dict(PREDICTOR["probabilities"], draw=0.4)}
    with pytest.raises(ValueError, match="sum to one"):
        orchestrate_fixture_markets(fixture=FIXTURE, generated_at_utc=WHEN,
            predictor_result=bad, market_contracts={"match_winner": CONTRACTS["match_winner"]},
            readiness_reports={"match_winner": REPORTS["match_winner"]})

def test_rejects_overlapping_double_chance_contract():
    contract = {"1x": "double_chance_1x", "12": "double_chance_12", "x2": "double_chance_x2"}
    raw = dict(PREDICTOR["probabilities"], double_chance_1x=0.75, double_chance_12=0.75, double_chance_x2=0.5)
    with pytest.raises(ValueError, match="sum to one"):
        orchestrate_fixture_markets(fixture=FIXTURE, generated_at_utc=WHEN,
            predictor_result={"probabilities": raw}, market_contracts={"double_chance": contract},
            readiness_reports={"double_chance": REPORTS["match_winner"]})

def test_rejects_naive_generation_timestamp():
    with pytest.raises(ValueError, match="timezone-aware"):
        orchestrate_fixture_markets(fixture=FIXTURE, generated_at_utc=datetime(2026, 12, 13),
            predictor_result=PREDICTOR, market_contracts=CONTRACTS, readiness_reports=REPORTS)

def test_rejects_bad_calibrator_output():
    with pytest.raises(ValueError, match="sum to one"):
        orchestrate_fixture_markets(fixture=FIXTURE, generated_at_utc=WHEN,
            predictor_result=PREDICTOR, market_contracts={"match_winner": CONTRACTS["match_winner"]},
            readiness_reports={"match_winner": REPORTS["match_winner"]},
            calibrators={"match_winner": lambda values: [0.8, 0.3, 0.2]})


def test_model_wrapper_uses_existing_predictor(monkeypatch):
    from datetime import timedelta
    from types import SimpleNamespace
    import omegaplus_engine.evaluation.model_predictors as predictors
    from omegaplus_engine.evaluation.market_orchestration import orchestrate_model_fixture

    captured = {}
    def factory(model_name, **kwargs):
        def predict(history, context):
            captured["model"] = model_name
            captured["history"] = history
            captured["context"] = context
            return {
                "home_win": 0.5, "draw": 0.25, "away_win": 0.25,
                "_model": model_name, "_training_rows": len(history),
                "_fit_cutoff_utc": context.kickoff_utc,
            }
        return predict
    monkeypatch.setattr(predictors, "make_model_predictor", factory)
    kickoff = WHEN + timedelta(days=1)
    fixture = dict(FIXTURE, kickoff_utc=kickoff)
    history = [SimpleNamespace(kickoff_utc=WHEN)]
    result = orchestrate_model_fixture(
        fixture=fixture, eligible_history=history, generated_at_utc=WHEN,
        model_name="hybrid",
        market_contracts={"match_winner": CONTRACTS["match_winner"]},
        readiness_reports={"match_winner": REPORTS["match_winner"]},
    )
    assert captured["model"] == "hybrid"
    assert captured["history"] == tuple(history)
    assert captured["context"].kickoff_utc == kickoff
    assert result["forecasts"]["match_winner"]["probabilities"]["home"] == 0.5


def test_model_wrapper_rejects_history_after_cutoff():
    from datetime import timedelta
    from types import SimpleNamespace
    from omegaplus_engine.evaluation.market_orchestration import orchestrate_model_fixture
    kickoff = WHEN + timedelta(days=1)
    with pytest.raises(ValueError, match="at or after prediction cutoff"):
        orchestrate_model_fixture(
            fixture=dict(FIXTURE, kickoff_utc=kickoff),
            eligible_history=[SimpleNamespace(kickoff_utc=kickoff)],
            generated_at_utc=WHEN, model_name="hybrid",
            market_contracts={"match_winner": CONTRACTS["match_winner"]},
            readiness_reports={"match_winner": REPORTS["match_winner"]},
        )
