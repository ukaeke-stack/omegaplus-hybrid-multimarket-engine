from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold
from omegaplus_engine.strategy.registry import ExperimentRegistry
from omegaplus_engine.strategy.workflow import run_registered_candidate_cohort

UTC = timezone.utc
BASE = datetime(2025, 1, 1, tzinfo=UTC)


def candidate(family="poisson_decay", half_life=90):
    params = {"half_life_days": half_life, "prior_strength": 8}
    if family == "dixon_coles_decay":
        params["rho"] = -0.05
    return StrategyCandidate("over_2_5", family, params, "test:cohort", "Cohort orchestration test.")


def records():
    scores = ((2, 1), (0, 0), (1, 2), (3, 1), (1, 1), (2, 2), (0, 1), (4, 0))
    teams = (("A", "B"), ("B", "C"), ("C", "A"))
    rows = []
    for day in range(1, 25):
        kickoff = BASE + timedelta(days=day)
        rows.append(MatchRecord(str(day), kickoff, "League", *teams[(day - 1) % 3],
                                *scores[(day - 1) % 8], "test-source", kickoff + timedelta(hours=2)))
    return rows


def folds():
    return (
        EvaluationFold("fold-1", BASE + timedelta(days=8), BASE + timedelta(days=9), BASE + timedelta(days=15)),
        EvaluationFold("fold-2", BASE + timedelta(days=15), BASE + timedelta(days=16), BASE + timedelta(days=23)),
    )


def run(registry, *, minimum_total_samples=1):
    return run_registered_candidate_cohort(
        (candidate(), candidate(half_life=180)), records(), folds(), registry,
        dataset_fingerprint="sha256:" + "a" * 64, feature_version="features-v1",
        fit_cutoff_utc=BASE + timedelta(days=8), holdout_id="sealed-holdout-v1",
        policy_version="research-v1", evaluated_at_utc=BASE + timedelta(days=24),
        champion=candidate("dixon_coles_decay"), bootstrap_iterations=200,
        minimum_total_samples=minimum_total_samples,
    )


def test_registered_cohort_persists_full_evidence_and_familywise_ranking():
    registry = ExperimentRegistry()
    result = run(registry)
    assert len(result["experiment_ids"]) == 2
    assert len(result["ranking"]) == 2
    assert result["promotion_eligible"] is False
    for experiment_id in result["experiment_ids"]:
        stored = registry.get(experiment_id)
        assert stored["status"] == "evaluated"
        assert len(stored["fold_comparisons"]) == 4
        evidence = stored["evaluation_artifact"]["evidence"]
        assert len(evidence["forecast_rows"]) == 13
        assert evidence["cohort_context"]["cohort_fingerprint"] == result["evidence_fingerprint"]
        assert evidence["cohort_rank"] in (1, 2)
    registry.close()


def test_failed_cohort_leaves_all_registered_experiments_proposed():
    registry = ExperimentRegistry()
    with pytest.raises(ValueError, match="minimum_total_samples"):
        run(registry, minimum_total_samples=100)
    stored = registry.list_experiments()
    assert len(stored) == 2
    assert all(item["status"] == "proposed" for item in stored)
    assert all(item["fold_comparisons"] == [] for item in stored)
    assert all(item["evaluation_artifact"] is None for item in stored)
    registry.close()
