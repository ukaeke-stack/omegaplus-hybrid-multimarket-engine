from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.evaluation import (
    EvaluationFold, evaluate_candidate_cohort as _evaluate_candidate_cohort,
    evaluate_rolling_origin as _evaluate_rolling_origin,
)

UTC = timezone.utc
TEST_SOURCE = DataSource(source_id="test-source", provider_name="Synthetic test source",
                        source_type="public_dataset", enabled=True, training_approved=True)
BASE = datetime(2025, 1, 1, tzinfo=UTC)

TEST_SOURCE_REGISTRY = {TEST_SOURCE.source_id: TEST_SOURCE}


def evaluate_rolling_origin(*args, **kwargs):
    kwargs.setdefault("source_registry", TEST_SOURCE_REGISTRY)
    return _evaluate_rolling_origin(*args, **kwargs)


def evaluate_candidate_cohort(*args, **kwargs):
    kwargs.setdefault("source_registry", TEST_SOURCE_REGISTRY)
    return _evaluate_candidate_cohort(*args, **kwargs)



def record(mid, day, home, away, hg, ag, *, retrieved_day=None, competition="League"):
    kickoff = BASE + timedelta(days=day)
    available = kickoff + timedelta(hours=2) if retrieved_day is None else BASE + timedelta(days=retrieved_day)
    return MatchRecord(mid, kickoff, competition, home, away, hg, ag, "test-source", available)


def candidate(family="poisson_decay"):
    params = {"half_life_days": 90, "prior_strength": 8}
    if family == "dixon_coles_decay":
        params["rho"] = -0.05
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family=family,
        parameters=params,
        code_version="test:evaluator",
        hypothesis="Test rolling-origin evaluation.",
    )


def dataset():
    rows = []
    teams = [("A", "B"), ("B", "C"), ("C", "A")]
    scores = [(2, 1), (0, 0), (1, 2), (3, 1), (1, 1), (2, 2), (0, 1), (4, 0)]
    for day in range(1, 25):
        home, away = teams[(day - 1) % len(teams)]
        hg, ag = scores[(day - 1) % len(scores)]
        rows.append(record(str(day), day, home, away, hg, ag))
    return rows


def folds():
    return (
        EvaluationFold("fold-1", BASE + timedelta(days=8), BASE + timedelta(days=9), BASE + timedelta(days=15)),
        EvaluationFold("fold-2", BASE + timedelta(days=15), BASE + timedelta(days=16), BASE + timedelta(days=23)),
    )


def test_evaluator_scores_candidate_and_benchmarks_on_identical_fixtures():
    result = evaluate_rolling_origin(candidate(), dataset(), folds(), champion=candidate("dixon_coles_decay"))
    assert result["sample_size"] == 13
    assert result["metrics"]["candidate"]["sample_size"] == 13
    assert result["metrics"]["champion"]["sample_size"] == 13
    assert result["metrics"]["league_prevalence"]["sample_size"] == 13
    assert len(result["folds"]) == 2
    assert result["promotion_eligible"] is False
    assert result["status"] == "research_evaluation_not_promotion_evidence"
    assert result["paired_deltas"]["champion"]["brier_score_delta_candidate_minus_benchmark"] == pytest.approx(
        result["metrics"]["candidate"]["brier_score"] - result["metrics"]["champion"]["brier_score"]
    )
    assert result["evidence_fingerprint"].startswith("sha256:")
    interval = result["paired_deltas"]["champion"]["brier_score_delta_confidence_interval"]
    assert interval["method"] == "paired_stratified_circular_moving_block_bootstrap"
    assert interval["iterations"] == 2000
    assert interval["lower"] <= interval["upper"]
    repeated = evaluate_rolling_origin(
        candidate(), dataset(), folds(), champion=candidate("dixon_coles_decay")
    )
    assert repeated["paired_deltas"] == result["paired_deltas"]


def test_evaluator_excludes_late_available_training_results():
    rows = dataset()
    rows.append(record("late", 2, "A", "B", 9, 9, retrieved_day=9))
    result = evaluate_rolling_origin(candidate(), rows, folds())
    assert result["folds"][0]["training_sample_size"] == 7


def test_evaluator_runs_governed_expected_goals_candidate_on_identical_fixture_windows():
    governed = StrategyCandidate(
        market_id="over_2_5",
        strategy_family="governed_expected_goals",
        parameters={"prior_strength": 8},
        code_version="test:governed-eg",
        hypothesis="Evaluate governed venue-split expected-goals model.",
    )
    result = evaluate_rolling_origin(
        governed, dataset(), folds(), readiness_audit_fingerprint="b" * 64,
        source_registry={TEST_SOURCE.source_id: TEST_SOURCE},
    )
    assert result["sample_size"] == 13
    assert result["metrics"]["candidate"]["sample_size"] == 13
    assert result["promotion_eligible"] is False
    assert result["status"] == "research_evaluation_not_promotion_evidence"
    assert all(0 <= row["candidate"] <= 1 for row in result["forecast_rows"])


def test_evaluator_rejects_fold_order_and_overlap():
    first = EvaluationFold("a", BASE, BASE + timedelta(days=2), BASE + timedelta(days=8))
    second = EvaluationFold("b", BASE + timedelta(days=4), BASE + timedelta(days=6), BASE + timedelta(days=10))
    with pytest.raises(ValueError, match="must not overlap"):
        evaluate_rolling_origin(candidate(), dataset(), (first, second))


def test_evaluator_rejects_insufficient_sample_size():
    with pytest.raises(ValueError, match="minimum_samples_per_fold"):
        evaluate_rolling_origin(
            candidate(), dataset(),
            (EvaluationFold("tiny", BASE + timedelta(days=8), BASE + timedelta(days=9),
                            BASE + timedelta(days=10)),),
            minimum_samples_per_fold=5,
        )


def test_evaluator_rejects_unsupported_market_and_strategy_family():
    wrong_market = StrategyCandidate("btts", "poisson_decay", {"half_life_days": 90, "prior_strength": 8},
                                     "test", "wrong market")
    with pytest.raises(ValueError, match="over_2_5"):
        evaluate_rolling_origin(wrong_market, dataset(), folds())
    unsupported = StrategyCandidate("over_2_5", "poisson_dc_blend",
                                     {"half_life_days": 90, "prior_strength": 8, "rho": -0.05,
                                      "poisson_weight": 0.5}, "test", "not executable")
    with pytest.raises(ValueError, match="unsupported"):
        evaluate_rolling_origin(unsupported, dataset(), folds())



def test_evaluator_validates_bootstrap_configuration():
    with pytest.raises(ValueError, match="at least 100"):
        evaluate_rolling_origin(candidate(), dataset(), folds(), bootstrap_iterations=50)
    with pytest.raises(ValueError, match="confidence_level"):
        evaluate_rolling_origin(candidate(), dataset(), folds(), confidence_level=1.0)



def test_evaluator_reports_calibration_and_competition_segments():
    result = evaluate_rolling_origin(candidate(), dataset(), folds())
    diagnostics = result["metrics"]["candidate"]["calibration"]
    assert diagnostics["bin_count"] == 10
    assert 0 <= diagnostics["expected_calibration_error"] <= 1
    assert 0 <= diagnostics["maximum_calibration_error"] <= 1
    assert sum(item["sample_size"] for item in diagnostics["reliability_bins"]) == 13
    assert result["metrics"]["candidate"]["by_competition"]["League"]["sample_size"] == 13
    assert all("calibration" in item for item in result["metrics"]["candidate"]["by_competition"].values())


def test_candidate_cohort_uses_familywise_adjusted_intervals_and_never_promotes():
    first = candidate()
    second = StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": 180, "prior_strength": 8},
        code_version="test:evaluator",
        hypothesis="Longer decay half-life comparison.",
    )
    result = evaluate_candidate_cohort(
        (first, second), dataset(), folds(),
        champion=candidate("dixon_coles_decay"),
        bootstrap_iterations=500,
    )
    assert result["comparison_count"] == 8
    assert result["familywise_adjusted_confidence_level"] == pytest.approx(0.99375)
    assert len(result["ranking"]) == 2
    assert result["ranking"][0]["rank"] == 1
    assert all(item["research_status"] == "candidate_research_rank_only" for item in result["ranking"])
    assert result["promotion_eligible"] is False
    assert result["evidence_fingerprint"].startswith("sha256:")
    for evaluation in result["candidate_evaluations"]:
        interval = evaluation["paired_deltas"]["champion"]["brier_score_delta_confidence_interval"]
        assert interval["confidence_level"] == pytest.approx(0.99375)


def test_candidate_cohort_rejects_duplicate_candidates():
    item = candidate()
    with pytest.raises(ValueError, match="duplicate"):
        evaluate_candidate_cohort((item, item), dataset(), folds())



def test_prevalence_baseline_uses_competition_history_not_global_pool():
    rows = dataset()
    # Make the training history for this competition all unders, while the other
    # competition's training outcomes remain mixed.
    rows[0] = record("1", 1, "A", "B", 0, 0, competition="Cup")
    rows[1] = record("2", 2, "B", "C", 1, 0, competition="Cup")
    rows[2] = record("3", 3, "C", "A", 0, 1, competition="Cup")
    rows[3] = record("4", 4, "A", "B", 1, 0, competition="Cup")
    rows[4] = record("5", 5, "B", "C", 0, 0, competition="Cup")
    rows[5] = record("6", 6, "C", "A", 1, 0, competition="Cup")
    rows[8] = record("9", 9, "A", "B", 2, 1, competition="Cup")
    result = evaluate_rolling_origin(
        candidate(), rows,
        (EvaluationFold("cup", BASE + timedelta(days=8), BASE + timedelta(days=9),
                        BASE + timedelta(days=10)),),
    )
    baseline = result["forecast_rows"][0]["league_prevalence"]
    assert baseline == 0.0
