from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import ExperimentManifest, StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold
from omegaplus_engine.strategy.experiment import evaluate_registered_experiment
from omegaplus_engine.strategy.registry import ExperimentRegistry

UTC = timezone.utc
BASE = datetime(2025, 1, 1, tzinfo=UTC)


def _candidate(family="poisson_decay"):
    params = {"half_life_days": 90, "prior_strength": 8}
    if family == "dixon_coles_decay":
        params["rho"] = -0.05
    return StrategyCandidate(
        market_id="over_2_5", strategy_family=family, parameters=params,
        code_version="test:registered-experiment", hypothesis="Verify durable experiment orchestration.",
    )


def _records():
    teams = (("A", "B"), ("B", "C"), ("C", "A"))
    scores = ((2, 1), (0, 0), (1, 2), (3, 1), (1, 1), (2, 2), (0, 1), (4, 0))
    rows = []
    for day in range(1, 25):
        home, away = teams[(day - 1) % len(teams)]
        hg, ag = scores[(day - 1) % len(scores)]
        kickoff = BASE + timedelta(days=day)
        rows.append(MatchRecord(
            str(day), kickoff, "League", home, away, hg, ag, "test-source",
            kickoff + timedelta(hours=2),
        ))
    return rows


def _manifest():
    cutoff_1 = BASE + timedelta(days=8)
    cutoff_2 = BASE + timedelta(days=15)
    return ExperimentManifest(
        candidate=_candidate(), dataset_fingerprint="sha256:fixture-set-v1",
        feature_version="features-v1", fit_cutoff_utc=cutoff_1,
        evaluation_windows=(
            (BASE + timedelta(days=9), BASE + timedelta(days=15)),
            (BASE + timedelta(days=16), BASE + timedelta(days=23)),
        ),
        benchmark_ids=("league_prevalence", "champion"),
        metric_names=("brier_score", "log_loss"), holdout_id="sealed-holdout-v1",
        policy_version="research-policy-v1",
    )


def test_registered_evaluation_persists_comparisons_and_complete_artifact():
    registry = ExperimentRegistry()
    manifest = _manifest()
    folds = (
        EvaluationFold("fold-1", BASE + timedelta(days=8), BASE + timedelta(days=9), BASE + timedelta(days=15)),
        EvaluationFold("fold-2", BASE + timedelta(days=15), BASE + timedelta(days=16), BASE + timedelta(days=23)),
    )
    evaluated_at = BASE + timedelta(days=24)
    registry.register(manifest, created_at_utc=BASE)
    result = evaluate_registered_experiment(
        registry, manifest, _records(), folds,
        benchmark_id_map={"league_prevalence": "league_prevalence", "champion": "champion"},
        evaluated_at_utc=evaluated_at, champion=_candidate("dixon_coles_decay"),
        bootstrap_iterations=200,
    )
    stored = registry.get(manifest.experiment_id)
    assert result["status"] == "evaluated_research_only"
    assert result["promotion_eligible"] is False
    assert stored["status"] == "evaluated"
    assert len(stored["fold_comparisons"]) == 4
    artifact = stored["evaluation_artifact"]
    assert artifact["evidence_fingerprint"] == result["evidence"]["evidence_fingerprint"]
    assert len(artifact["evidence"]["forecast_rows"]) == 13
    assert artifact["evidence"]["promotion_eligible"] is False
    retry = evaluate_registered_experiment(
        registry, manifest, _records(), folds,
        benchmark_id_map={"league_prevalence": "league_prevalence", "champion": "champion"},
        evaluated_at_utc=evaluated_at, champion=_candidate("dixon_coles_decay"),
        bootstrap_iterations=200,
    )
    assert retry["artifact_id"] == result["artifact_id"]
    assert retry["comparison_ids"] == result["comparison_ids"]
    registry.close()


def test_registered_evaluation_rejects_window_or_benchmark_mismatch():
    registry = ExperimentRegistry()
    manifest = _manifest()
    folds = (
        EvaluationFold("fold-1", BASE + timedelta(days=8), BASE + timedelta(days=9), BASE + timedelta(days=15)),
        EvaluationFold("fold-2", BASE + timedelta(days=15), BASE + timedelta(days=16), BASE + timedelta(days=23)),
    )
    registry.register(manifest, created_at_utc=BASE)
    with pytest.raises(ValueError, match="exactly the active evaluator benchmarks"):
        evaluate_registered_experiment(
            registry, manifest, _records(), folds,
            benchmark_id_map={"league_prevalence": "league_prevalence"},
            evaluated_at_utc=BASE + timedelta(days=24),
            champion=_candidate("dixon_coles_decay"),
        )
    registry.close()
