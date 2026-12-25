from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.runner import fit_decayed_goal_rate_model, run_strategy_candidate

UTC = timezone.utc
CUTOFF = datetime(2025, 9, 1, tzinfo=UTC)


def match(mid, days_ago, home, away, hg, ag, *, available_days_ago=None):
    available = days_ago if available_days_ago is None else available_days_ago
    return MatchRecord(
        mid, CUTOFF - timedelta(days=days_ago), "League", home, away, hg, ag,
        "verified-test-source", CUTOFF - timedelta(days=available),
    )


def availability(rows):
    # Synthetic test evidence: independently supplied result-availability times.
    return {row.match_id: row.kickoff_utc + timedelta(hours=2) for row in rows}


def history():
    return [
        match("1", 10, "A", "B", 3, 1),
        match("2", 20, "B", "A", 0, 1),
        match("3", 40, "A", "C", 2, 2),
        match("4", 80, "C", "B", 1, 0),
        match("5", 120, "B", "C", 2, 1),
    ]


def test_fit_excludes_cutoff_future_and_late_available_results():
    rows = history() + [
        match("future", -1, "A", "B", 9, 9),
        match("late-result", 5, "A", "B", 8, 8, available_days_ago=-1),
    ]
    evidence = availability(rows)
    evidence["late-result"] = CUTOFF + timedelta(hours=1)
    model = fit_decayed_goal_rate_model(rows, fit_cutoff_utc=CUTOFF, half_life_days=60, result_available_at_utc_by_match_id=evidence)
    assert model.training_rows == 5
    assert model.fit_cutoff_utc == CUTOFF


def test_half_life_changes_weighted_rates_and_produces_valid_market_probability():
    short = fit_decayed_goal_rate_model(history(), fit_cutoff_utc=CUTOFF, half_life_days=15, result_available_at_utc_by_match_id=availability(history()))
    long = fit_decayed_goal_rate_model(history(), fit_cutoff_utc=CUTOFF, half_life_days=180, result_available_at_utc_by_match_id=availability(history()))
    assert short.global_home_rate != pytest.approx(long.global_home_rate)
    prediction = long.predict(home_team="A", away_team="B", competition="League")
    assert 0 <= prediction["over_2_5_probability"] <= 1
    assert prediction["training_rows"] == 5


def test_candidate_runner_executes_poisson_and_dixon_coles_families():
    for family, params in (
        ("poisson_decay", {"half_life_days": 60, "prior_strength": 8}),
        ("dixon_coles_decay", {"half_life_days": 60, "prior_strength": 8, "rho": -0.05}),
    ):
        candidate = StrategyCandidate(
            market_id="over_2_5", strategy_family=family, parameters=params,
            code_version="test:runner", hypothesis="Test executable strategy.",
        )
        result = run_strategy_candidate(
            candidate, history(), fit_cutoff_utc=CUTOFF,
            result_available_at_utc_by_match_id=availability(history()),
            home_team="A", away_team="B", competition="League",
        )
        assert result["candidate_id"] == candidate.candidate_id
        assert result["status"] == "research_forecast_not_validated"
        assert 0 <= result["prediction"]["over_2_5_probability"] <= 1


def test_candidate_runner_rejects_unimplemented_blend_family():
    candidate = StrategyCandidate(
        market_id="over_2_5", strategy_family="poisson_dc_blend",
        parameters={"half_life_days": 60, "prior_strength": 8, "rho": -0.05, "poisson_weight": 0.5},
        code_version="test:runner", hypothesis="Blend candidate is not implemented yet.",
    )
    with pytest.raises(ValueError, match="not yet executable"):
        run_strategy_candidate(
            candidate, history(), fit_cutoff_utc=CUTOFF,
            result_available_at_utc_by_match_id=availability(history()),
            home_team="A", away_team="B", competition="League",
        )


@pytest.mark.parametrize("half_life", [0, -1, float("nan"), float("inf")])
def test_invalid_half_life_is_rejected(half_life):
    with pytest.raises(ValueError, match="half_life_days"):
        fit_decayed_goal_rate_model(history(), fit_cutoff_utc=CUTOFF, half_life_days=half_life, result_available_at_utc_by_match_id=availability(history()))


def test_candidate_runner_rejects_market_mismatch():
    candidate = StrategyCandidate(
        market_id="match_result_1x2", strategy_family="poisson_decay",
        parameters={"half_life_days": 60, "prior_strength": 8},
        code_version="test:runner", hypothesis="Wrong market must not receive an over-goals probability.",
    )
    with pytest.raises(ValueError, match="only the over_2_5 market contract"):
        run_strategy_candidate(
            candidate, history(), fit_cutoff_utc=CUTOFF,
            result_available_at_utc_by_match_id=availability(history()),
            home_team="A", away_team="B", competition="League",
        )


def test_ingestion_retrieval_timestamp_is_not_result_availability_evidence():
    rows = history()
    # Without a separately supplied evidence timestamp, none of these rows may train.
    with pytest.raises(ValueError, match="no results were available"):
        fit_decayed_goal_rate_model(
            rows, fit_cutoff_utc=CUTOFF, half_life_days=60,
            result_available_at_utc_by_match_id={},
        )


def test_result_availability_evidence_must_be_timezone_aware_and_after_kickoff():
    rows = history()
    evidence = availability(rows)
    evidence["1"] = datetime(2025, 8, 1)
    with pytest.raises(ValueError, match="timezone-aware"):
        fit_decayed_goal_rate_model(
            rows, fit_cutoff_utc=CUTOFF, half_life_days=60,
            result_available_at_utc_by_match_id=evidence,
        )
    evidence["1"] = rows[0].kickoff_utc - timedelta(seconds=1)
    with pytest.raises(ValueError, match="cannot precede fixture kickoff"):
        fit_decayed_goal_rate_model(
            rows, fit_cutoff_utc=CUTOFF, half_life_days=60,
            result_available_at_utc_by_match_id=evidence,
        )


def test_result_availability_evidence_rejects_unknown_match_ids():
    rows = history()
    evidence = availability(rows)
    evidence["not-in-history"] = CUTOFF - timedelta(days=2)
    with pytest.raises(ValueError, match="unknown match IDs"):
        fit_decayed_goal_rate_model(
            rows, fit_cutoff_utc=CUTOFF, half_life_days=60,
            result_available_at_utc_by_match_id=evidence,
        )


def test_result_available_exactly_at_fit_cutoff_is_excluded():
    rows = history()
    evidence = availability(rows)
    evidence["1"] = CUTOFF
    model = fit_decayed_goal_rate_model(
        rows, fit_cutoff_utc=CUTOFF, half_life_days=60,
        result_available_at_utc_by_match_id=evidence,
    )
    assert model.training_rows == len(rows) - 1


def test_result_available_after_fit_cutoff_is_excluded_even_if_retrieved_earlier():
    rows = history()
    evidence = availability(rows)
    evidence["1"] = CUTOFF + timedelta(microseconds=1)
    model = fit_decayed_goal_rate_model(
        rows, fit_cutoff_utc=CUTOFF, half_life_days=60,
        result_available_at_utc_by_match_id=evidence,
    )
    assert model.training_rows == len(rows) - 1
