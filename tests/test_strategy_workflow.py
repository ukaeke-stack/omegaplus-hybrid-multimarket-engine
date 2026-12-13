from datetime import datetime, timedelta, timezone
import pytest
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold
from omegaplus_engine.strategy.registry import ExperimentRegistry
from omegaplus_engine.strategy.workflow import run_registered_candidate_cohort

UTC = timezone.utc
BASE = datetime(2025, 1, 1, tzinfo=UTC)

def candidate(family="poisson_decay"):
    params = {"half_life_days": 90, "prior_strength": 8}
    if family == "dixon_coles_decay":
        params["rho"] = -0.05
    return StrategyCandidate("over_2_5", family, params, "test:workflow",
                             "Verify registration precedes paired evaluation.")

def records():
    scores = [(2, 1), (0, 0), (1, 2), (3, 1), (1, 1), (2, 2),
              (0, 1), (4, 0), (2, 0), (1, 2), (0, 0), (3, 2)]
    teams = [("A", "B"), ("B", "C"), ("C", "A")]
    return [
        MatchRecord(str(day), BASE + timedelta(days=day), "League",
                    *teams[(day - 1) % 3], *scores[(day - 1) % len(scores)],
                    "test-source", BASE + timedelta(days=day, hours=2))
        for day in range(1, 13)
    ]

def folds():
    return (
        EvaluationFold("fold-1", BASE + timedelta(days=4), BASE + timedelta(days=5),
                       BASE + timedelta(days=8)),
        EvaluationFold("fold-2", BASE + timedelta(days=8), BASE + timedelta(days=9),
                       BASE + timedelta(days=12)),
    )

def test_workflow_registers_before_evaluation_and_persists_all_comparisons():
    registry = ExperimentRegistry()
    models = (candidate(), candidate("dixon_coles_decay"))
    result = run_registered_candidate_cohort(
        models, records(), folds(), registry,
        dataset_fingerprint="sha256:" + "a" * 64, feature_version="features:v1",
        fit_cutoff_utc=BASE, holdout_id="sealed-holdout-v1",
        policy_version="research-policy-v1", champion=candidate("dixon_coles_decay"),
        bootstrap_iterations=200, confidence_level=0.95,
    )
    assert len(result["experiment_ids"]) == 2
    assert result["registry_status"] == "evaluated"
    assert result["promotion_eligible"] is False
    for experiment_id in result["experiment_ids"]:
        stored = registry.get(experiment_id)
        assert stored["status"] == "evaluated"
        assert stored["manifest"]["fold_fit_cutoffs_utc"] == [
            "2025-01-05T00:00:00Z", "2025-01-09T00:00:00Z"
        ]
        assert len(stored["fold_comparisons"]) == 4
        assert [event["status"] for event in stored["events"]] == ["proposed", "evaluated"]
    registry.close()

def test_failed_evaluation_leaves_registered_experiments_proposed():
    registry = ExperimentRegistry()
    model = candidate()
    with pytest.raises(ValueError, match="minimum_total_samples"):
        run_registered_candidate_cohort(
            (model,), records(), folds(), registry,
            dataset_fingerprint="sha256:" + "b" * 64, feature_version="features:v1",
            fit_cutoff_utc=BASE, holdout_id="sealed-holdout-v1",
            policy_version="research-policy-v1", minimum_total_samples=100,
            bootstrap_iterations=200,
        )
    stored = registry.list_experiments()[0]
    assert stored["candidate_id"] == model.candidate_id
    assert stored["status"] == "proposed"
    assert stored["fold_comparisons"] == []
    registry.close()

def test_workflow_rejects_mixed_market_cohort_before_registration():
    registry = ExperimentRegistry()
    invalid = StrategyCandidate("btts", "poisson_decay",
        {"half_life_days": 90, "prior_strength": 8}, "test:workflow",
        "Unsupported market for this workflow.")
    with pytest.raises(ValueError, match="same market"):
        run_registered_candidate_cohort(
            (candidate(), invalid), records(), folds(), registry,
            dataset_fingerprint="sha256:" + "c" * 64, feature_version="features:v1",
            fit_cutoff_utc=BASE, holdout_id="sealed-holdout-v1",
            policy_version="research-policy-v1",
        )
    assert registry.list_experiments() == []
    registry.close()
