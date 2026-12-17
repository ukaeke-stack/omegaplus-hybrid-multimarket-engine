from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.runner import fit_decayed_goal_rate_model, run_strategy_candidate

UTC = timezone.utc
CUTOFF = datetime(2025, 9, 1, tzinfo=UTC)
SOURCE = DataSource(source_id="verified-test-source", provider_name="Synthetic test source",
                    source_type="public_dataset", enabled=True, training_approved=True)
SOURCE_REGISTRY = {SOURCE.source_id: SOURCE}


def match(mid, days_ago, home, away, hg, ag, *, available_days_ago=None):
    available = days_ago if available_days_ago is None else available_days_ago
    return MatchRecord(
        mid, CUTOFF - timedelta(days=days_ago), "League", home, away, hg, ag,
        "verified-test-source", CUTOFF - timedelta(days=available),
    )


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
    model = fit_decayed_goal_rate_model(rows, fit_cutoff_utc=CUTOFF, half_life_days=60, source_registry=SOURCE_REGISTRY)
    assert model.training_rows == 5
    assert model.fit_cutoff_utc == CUTOFF


def test_half_life_changes_weighted_rates_and_produces_valid_market_probability():
    short = fit_decayed_goal_rate_model(history(), fit_cutoff_utc=CUTOFF, half_life_days=15, source_registry=SOURCE_REGISTRY)
    long = fit_decayed_goal_rate_model(history(), fit_cutoff_utc=CUTOFF, half_life_days=180, source_registry=SOURCE_REGISTRY)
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
            home_team="A", away_team="B", competition="League", source_registry=SOURCE_REGISTRY,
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
            home_team="A", away_team="B", competition="League",
        )


@pytest.mark.parametrize("half_life", [0, -1, float("nan"), float("inf")])
def test_invalid_half_life_is_rejected(half_life):
    with pytest.raises(ValueError, match="half_life_days"):
        fit_decayed_goal_rate_model(history(), fit_cutoff_utc=CUTOFF, half_life_days=half_life, source_registry=SOURCE_REGISTRY)


def test_candidate_runner_rejects_market_mismatch():
    candidate = StrategyCandidate(
        market_id="match_result_1x2", strategy_family="poisson_decay",
        parameters={"half_life_days": 60, "prior_strength": 8},
        code_version="test:runner", hypothesis="Wrong market must not receive an over-goals probability.",
    )
    with pytest.raises(ValueError, match="only the over_2_5 market contract"):
        run_strategy_candidate(
            candidate, history(), fit_cutoff_utc=CUTOFF,
            home_team="A", away_team="B", competition="League",
        )


def test_decayed_fitter_rejects_missing_and_unapproved_sources():
    with pytest.raises(PermissionError, match="source_registry is required"):
        fit_decayed_goal_rate_model(history(), fit_cutoff_utc=CUTOFF, half_life_days=60)
    unapproved = DataSource(source_id="verified-test-source", provider_name="Synthetic test source",
                            source_type="public_dataset", enabled=True, training_approved=False)
    with pytest.raises(PermissionError, match="not approved for model training"):
        fit_decayed_goal_rate_model(history(), fit_cutoff_utc=CUTOFF, half_life_days=60,
                                    source_registry={unapproved.source_id: unapproved})
