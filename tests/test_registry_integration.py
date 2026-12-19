from datetime import datetime, timedelta, timezone
import pytest

from omegaplus_engine.strategy.contracts import ExperimentManifest, StrategyCandidate
from omegaplus_engine.strategy.registry import ExperimentRegistry
from omegaplus_engine.validation.registry_integration import record_over25_gate_in_registry

UTC = timezone.utc
MODEL = "a" * 64
DATASET = "b" * 64


def setup():
    registry = ExperimentRegistry()
    candidate = StrategyCandidate(
        market_id="over_2_5", strategy_family="poisson_decay",
        parameters={"half_life_days": 90, "prior_strength": 8},
        code_version="git:unit-test", hypothesis="Test registry evidence handoff",
    )
    start = datetime(2025, 1, 1, tzinfo=UTC)
    windows = tuple(
        (start + timedelta(days=31 * i), start + timedelta(days=31 * i + 30))
        for i in range(3)
    )
    manifest = ExperimentManifest(
        candidate=candidate, dataset_fingerprint="sha256:" + DATASET,
        feature_version="v1", fit_cutoff_utc=datetime(2024, 12, 1, tzinfo=UTC),
        evaluation_windows=windows, benchmark_ids=("availability_safe_base_rate",),
        metric_names=("brier_score", "log_loss"), holdout_id="holdout-v1",
        policy_version="over25-gate-v1",
    )
    experiment_id = registry.register(manifest, created_at_utc=datetime(2024, 12, 2, tzinfo=UTC))
    rows = []
    for start_at, end_at in windows:
        rows.append({
            "window_start_utc": start_at.isoformat(),
            "window_end_utc": end_at.isoformat(),
            "sample_size": 200,
            "candidate_brier_score": 0.18, "baseline_brier_score": 0.20,
            "candidate_log_loss": 0.52, "baseline_log_loss": 0.55,
            "brier_improvement": 0.02, "log_loss_improvement": 0.03,
            "stable_improvement": True,
        })
    evidence = {
        "market": "over_2_5_goals", "candidate_artifact_sha256": MODEL,
        "dataset_sha256": DATASET, "evidence_sha256": "c" * 64,
        "research_quality_gate_passed": True, "lifecycle_status": "research_only",
        "promotion_eligible": False, "deployment_authorized": False,
        "windows": rows,
    }
    return registry, experiment_id, evidence


def test_gate_evidence_is_persisted_and_experiment_marked_evaluated():
    registry, experiment_id, evidence = setup()
    recorded = datetime(2025, 4, 5, tzinfo=UTC)
    result = record_over25_gate_in_registry(
        registry, experiment_id, evidence, candidate_artifact_sha256=MODEL,
        dataset_sha256=DATASET, recorded_at_utc=recorded,
    )
    snapshot = registry.get(experiment_id)
    assert snapshot["status"] == "evaluated"
    assert len(snapshot["fold_comparisons"]) == 3
    assert snapshot["evaluation_artifact"]["evidence"]["evidence_fingerprint"] == "sha256:" + "c" * 64
    assert result["event_id"]
    with pytest.raises(ValueError, match="only proposed"):
        record_over25_gate_in_registry(
            registry, experiment_id, evidence, candidate_artifact_sha256=MODEL,
            dataset_sha256=DATASET, recorded_at_utc=recorded,
        )
    registry.close()


def test_failed_gate_is_still_recorded_but_never_approved():
    registry, experiment_id, evidence = setup()
    evidence["research_quality_gate_passed"] = False
    result = record_over25_gate_in_registry(
        registry, experiment_id, evidence, candidate_artifact_sha256=MODEL,
        dataset_sha256=DATASET, recorded_at_utc=datetime(2025, 4, 5, tzinfo=UTC),
    )
    assert registry.get(experiment_id)["status"] == "evaluated"
    assert registry.get(experiment_id)["evaluation_artifact"]["evidence"]["research_quality_gate_passed"] is False
    registry.close()


def test_rejects_wrong_dataset_and_benchmark_manifest():
    registry, experiment_id, evidence = setup()
    with pytest.raises(ValueError, match="dataset digest"):
        record_over25_gate_in_registry(
            registry, experiment_id, evidence, candidate_artifact_sha256=MODEL,
            dataset_sha256="d" * 64, recorded_at_utc=datetime(2025, 4, 5, tzinfo=UTC),
        )
    registry.close()
