from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import ExperimentManifest, StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold
from omegaplus_engine.strategy.experiment import (
    evaluate_registered_cohort as _evaluate_registered_cohort,
    evaluate_registered_experiment as _evaluate_registered_experiment,
)
from omegaplus_engine.strategy.registry import ExperimentRegistry



def _availability(rows):
    # Explicit synthetic availability evidence for these deterministic test fixtures.
    return {row.match_id: row.retrieved_at_utc for row in rows}


def evaluate_registered_experiment(registry, manifest, matches, folds, **kwargs):
    rows = tuple(matches)
    return _evaluate_registered_experiment(
        registry, manifest, rows, folds,
        result_available_at_utc_by_match_id=_availability(rows), **kwargs,
    )


def evaluate_registered_cohort(registry, candidates, matches, folds, **kwargs):
    rows = tuple(matches)
    return _evaluate_registered_cohort(
        registry, candidates, rows, folds,
        result_available_at_utc_by_match_id=_availability(rows), **kwargs,
    )

UTC = timezone.utc
BASE = datetime(2025, 1, 1, tzinfo=UTC)


def candidate(family="poisson_decay"):
    params = {"half_life_days": 90, "prior_strength": 8}
    if family == "dixon_coles_decay":
        params["rho"] = -0.05
    return StrategyCandidate(
        market_id="over_2_5", strategy_family=family, parameters=params,
        code_version="test:registered-experiment", hypothesis="Verify durable experiment orchestration.",
    )


def champion():
    return candidate("dixon_coles_decay")


def benchmark_map():
    return {"league_prevalence": "league_prevalence", "champion": champion().candidate_id}


def records():
    teams = (("A", "B"), ("B", "C"), ("C", "A"))
    scores = ((2, 1), (0, 0), (1, 2), (3, 1), (1, 1), (2, 2), (0, 1), (4, 0))
    rows = []
    for day in range(1, 25):
        home, away = teams[(day - 1) % len(teams)]
        hg, ag = scores[(day - 1) % len(scores)]
        kickoff = BASE + timedelta(days=day)
        rows.append(MatchRecord(str(day), kickoff, "League", home, away, hg, ag,
                                "test-source", kickoff + timedelta(hours=2)))
    return rows


def manifest():
    cutoff = BASE + timedelta(days=8)
    return ExperimentManifest(
        candidate=candidate(), dataset_fingerprint="sha256:fixture-set-v1",
        feature_version="features-v1", fit_cutoff_utc=cutoff,
        evaluation_windows=(
            (BASE + timedelta(days=9), BASE + timedelta(days=15)),
            (BASE + timedelta(days=16), BASE + timedelta(days=23)),
        ),
        benchmark_ids=("league_prevalence", champion().candidate_id),
        metric_names=("brier_score", "log_loss"), holdout_id="sealed-holdout-v1",
        policy_version="research-policy-v1",
        fold_fit_cutoffs_utc=(
            BASE + timedelta(days=8),
            BASE + timedelta(days=15),
        ),
    )


def folds():
    return (
        EvaluationFold("fold-1", BASE + timedelta(days=8), BASE + timedelta(days=9), BASE + timedelta(days=15)),
        EvaluationFold("fold-2", BASE + timedelta(days=15), BASE + timedelta(days=16), BASE + timedelta(days=23)),
    )


def test_registered_evaluation_persists_complete_evidence_and_retries():
    registry = ExperimentRegistry()
    item = manifest()
    registry.register(item, created_at_utc=BASE)
    args = dict(
        benchmark_id_map=benchmark_map(),
        evaluated_at_utc=BASE + timedelta(days=24), champion=candidate("dixon_coles_decay"),
        bootstrap_iterations=200,
    )
    first = evaluate_registered_experiment(registry, item, records(), folds(), **args)
    stored = registry.get(item.experiment_id)
    assert stored["status"] == "evaluated"
    assert len(stored["fold_comparisons"]) == 4
    assert stored["manifest"]["fold_fit_cutoffs_utc"] == [
        "2025-01-09T00:00:00Z", "2025-01-16T00:00:00Z"
    ]
    artifact = stored["evaluation_artifact"]
    assert artifact["artifact_id"] == first["artifact_id"]
    assert len(artifact["evidence"]["forecast_rows"]) == 13
    assert artifact["evidence"]["training_fixture_ids"]
    assert artifact["evidence"]["evaluation_fixture_ids"]
    assert artifact["evidence"]["promotion_eligible"] is False
    second = evaluate_registered_experiment(registry, item, records(), folds(), **args)
    assert second["artifact_id"] == first["artifact_id"]
    assert second["comparison_ids"] == first["comparison_ids"]
    registry.close()


def test_registered_evaluation_rejects_incomplete_benchmark_mapping():
    registry = ExperimentRegistry()
    item = manifest()
    registry.register(item, created_at_utc=BASE)
    import pytest
    with pytest.raises(ValueError, match="exactly the active evaluator benchmarks"):
        evaluate_registered_experiment(
            registry, item, records(), folds(),
            benchmark_id_map={"league_prevalence": "league_prevalence"},
            evaluated_at_utc=BASE + timedelta(days=24), champion=candidate("dixon_coles_decay"),
        )
    registry.close()



def test_registered_evaluation_rejects_unregistered_fold_fit_cutoff():
    import pytest
    registry = ExperimentRegistry()
    item = manifest()
    invalid_folds = (
        folds()[0],
        EvaluationFold("fold-2", BASE + timedelta(days=14), BASE + timedelta(days=16),
                       BASE + timedelta(days=23)),
    )
    with pytest.raises(ValueError, match="fit cutoff does not match"):
        evaluate_registered_experiment(
            registry, item, records(), invalid_folds,
            benchmark_id_map={"league_prevalence": "league_prevalence",
                              "champion": champion().candidate_id},
            evaluated_at_utc=BASE + timedelta(days=24),
            champion=candidate("dixon_coles_decay"),
            bootstrap_iterations=200,
        )
    assert registry.list_experiments() == []
    registry.close()



def test_registered_cohort_applies_familywise_adjustment_and_persists_each_candidate():
    registry = ExperimentRegistry()
    first = candidate()
    second = StrategyCandidate(
        market_id="over_2_5", strategy_family="poisson_decay",
        parameters={"half_life_days": 180, "prior_strength": 8},
        code_version="test:registered-experiment",
        hypothesis="Compare a longer recency half-life.",
    )
    evaluated_at = datetime.now(UTC) + timedelta(seconds=10)
    result = evaluate_registered_cohort(
        registry, (first, second), records(), folds(),
        dataset_fingerprint="sha256:cohort-fixture-v1",
        feature_version="features-v1", holdout_id="sealed-cohort-holdout",
        policy_version="cohort-policy-v1",
        benchmark_id_map=benchmark_map(),
        evaluated_at_utc=evaluated_at,
        champion=candidate("dixon_coles_decay"),
        bootstrap_iterations=200, confidence_level=0.95,
    )
    assert result["comparison_count"] == 8
    assert result["familywise_adjusted_confidence_level"] == 0.99375
    assert result["registry_status"] == "evaluated_research_only"
    assert result["promotion_eligible"] is False
    assert len(result["experiment_ids"]) == 2
    for experiment_id in result["experiment_ids"]:
        stored = registry.get(experiment_id)
        assert stored["status"] == "evaluated"
        assert len(stored["fold_comparisons"]) == 4
        artifact = stored["evaluation_artifact"]["evidence"]
        assert len(artifact["ranking"]) == 2
        assert artifact["familywise_adjusted_confidence_level"] == 0.99375
        assert artifact["cohort_evidence_fingerprint"].startswith("sha256:")
        assert artifact["promotion_eligible"] is False
    registry.close()


def test_failed_registered_cohort_stays_proposed_without_partial_evidence():
    registry = ExperimentRegistry()
    first = candidate()
    second = StrategyCandidate(
        market_id="over_2_5", strategy_family="poisson_decay",
        parameters={"half_life_days": 180, "prior_strength": 8},
        code_version="test:registered-experiment",
        hypothesis="Compare a longer recency half-life.",
    )
    with pytest.raises(ValueError, match="minimum_total_samples"):
        evaluate_registered_cohort(
            registry, (first, second), records(), folds(),
            dataset_fingerprint="sha256:failed-cohort-v1",
            feature_version="features-v1", holdout_id="sealed-cohort-holdout",
            policy_version="cohort-policy-v1",
            benchmark_id_map=benchmark_map(),
            evaluated_at_utc=datetime.now(UTC) + timedelta(seconds=10),
            champion=candidate("dixon_coles_decay"),
            minimum_total_samples=1000, bootstrap_iterations=200,
        )
    experiments = registry.list_experiments()
    assert len(experiments) == 2
    assert all(item["status"] == "proposed" for item in experiments)
    assert all(item["fold_comparisons"] == [] for item in experiments)
    assert all(item["evaluation_artifact"] is None for item in experiments)
    registry.close()



def test_registered_cohort_rejects_benchmark_id_spoofing_before_registration():
    registry = ExperimentRegistry()
    first = candidate()
    second = StrategyCandidate(
        market_id="over_2_5", strategy_family="poisson_decay",
        parameters={"half_life_days": 180, "prior_strength": 8},
        code_version="test:registered-experiment",
        hypothesis="Compare a longer recency half-life.",
    )
    with pytest.raises(ValueError, match="champion benchmark ID must match"):
        evaluate_registered_cohort(
            registry, (first, second), records(), folds(),
            dataset_fingerprint="sha256:spoofed-benchmark-v1",
            feature_version="features-v1", holdout_id="sealed",
            policy_version="cohort-policy-v1",
            benchmark_id_map={"league_prevalence": "league_prevalence", "champion": "spoofed-champion"},
            evaluated_at_utc=datetime.now(UTC) + timedelta(seconds=10),
            champion=champion(), bootstrap_iterations=200,
        )
    assert registry.list_experiments() == []
    registry.close()


def test_registered_cohort_rejects_champion_reuse_as_a_candidate():
    registry = ExperimentRegistry()
    first = candidate()
    second = StrategyCandidate(
        market_id="over_2_5", strategy_family="poisson_decay",
        parameters={"half_life_days": 180, "prior_strength": 8},
        code_version="test:registered-experiment",
        hypothesis="Compare a longer recency half-life.",
    )
    with pytest.raises(ValueError, match="champion must be distinct"):
        evaluate_registered_cohort(
            registry, (first, second), records(), folds(),
            dataset_fingerprint="sha256:duplicate-champion-v1",
            feature_version="features-v1", holdout_id="sealed",
            policy_version="cohort-policy-v1",
            benchmark_id_map={"league_prevalence": "league_prevalence", "champion": first.candidate_id},
            evaluated_at_utc=datetime.now(UTC) + timedelta(seconds=10),
            champion=first, bootstrap_iterations=200,
        )
    assert registry.list_experiments() == []
    registry.close()



def test_registered_single_candidate_rejects_benchmark_identity_spoofing():
    registry = ExperimentRegistry()
    item = manifest()
    with pytest.raises(ValueError, match="champion benchmark ID must match"):
        evaluate_registered_experiment(
            registry, item, records(), folds(),
            benchmark_id_map={"league_prevalence": "league_prevalence", "champion": "spoofed"},
            evaluated_at_utc=datetime.now(UTC) + timedelta(seconds=10),
            champion=champion(), bootstrap_iterations=200,
        )
    assert registry.list_experiments() == []
    registry.close()


def test_registered_single_candidate_rejects_self_comparison():
    registry = ExperimentRegistry()
    item = manifest()
    same_candidate = item.candidate
    with pytest.raises(ValueError, match="champion must be distinct"):
        evaluate_registered_experiment(
            registry, item, records(), folds(),
            benchmark_id_map={"league_prevalence": "league_prevalence",
                              "champion": same_candidate.candidate_id},
            evaluated_at_utc=datetime.now(UTC) + timedelta(seconds=10),
            champion=same_candidate, bootstrap_iterations=200,
        )
    assert registry.list_experiments() == []
    registry.close()
