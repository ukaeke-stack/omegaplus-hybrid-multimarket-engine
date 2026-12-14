from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.approved_evidence import build_approved_evidence_manifest
from omegaplus_engine.strategy.contracts import ExperimentManifest, FoldComparison, StrategyCandidate
from omegaplus_engine.strategy.registry import ExperimentRegistry

UTC = timezone.utc


def setup_approved_registry():
    registry = ExperimentRegistry()
    fit = datetime(2024, 1, 1, tzinfo=UTC)
    candidate = StrategyCandidate(
        "over_2_5", "poisson_decay", {"half_life_days": 90},
        "test:approved-evidence", "Freeze evidence before any approval.",
    )
    manifest = ExperimentManifest(
        candidate=candidate, dataset_fingerprint="sha256:dataset",
        feature_version="features:v1", fit_cutoff_utc=fit,
        evaluation_windows=((fit + timedelta(days=1), fit + timedelta(days=31)),),
        benchmark_ids=("league_base_rate",), metric_names=("log_loss", "brier_score"),
        holdout_id="sealed-v1", policy_version="policy-v1",
    )
    registered = datetime(2024, 1, 1, tzinfo=UTC)
    evaluated = datetime(2024, 2, 2, tzinfo=UTC)
    registry.register(manifest, created_at_utc=registered)
    registry.record_fold_comparison(
        manifest.experiment_id,
        FoldComparison(
            fold_index=0, benchmark_id="league_base_rate", sample_size=20,
            candidate_log_loss=0.5, candidate_brier_score=0.2,
            benchmark_log_loss=0.6, benchmark_brier_score=0.22,
            evaluated_at_utc=evaluated,
        ),
    )
    evidence = {
        "candidate_id": candidate.candidate_id,
        "market_id": candidate.market_id,
        "evidence_fingerprint": "sha256:test-evidence",
        "promotion_eligible": False,
    }
    registry.record_evaluation_artifact(
        manifest.experiment_id, evidence, recorded_at_utc=evaluated,
    )
    registry.record_event(
        manifest.experiment_id, "evaluated", actor="research_runner",
        note="Complete evidence persisted.", occurred_at_utc=evaluated,
    )
    shadowed = datetime(2024, 2, 3, tzinfo=UTC)
    registry.record_event(
        manifest.experiment_id, "shadow", actor="shadow_runner",
        note="Prospective shadow review completed.", occurred_at_utc=shadowed,
    )
    registry.record_event(
        manifest.experiment_id, "approved", actor="human_reviewer",
        note="Approved exact research evidence for downstream review.",
        occurred_at_utc=datetime(2024, 2, 4, tzinfo=UTC), human_approval=True,
    )
    return registry, manifest.experiment_id


def test_approved_evidence_manifest_binds_exact_artifact_and_human_approval():
    registry, experiment_id = setup_approved_registry()
    first = build_approved_evidence_manifest(registry, experiment_id)
    second = build_approved_evidence_manifest(registry, experiment_id)
    assert first == second
    assert first.approved_by == "human_reviewer"
    approval_event = next(event for event in registry.get(experiment_id)["events"] if event["status"] == "approved")
    assert approval_event["human_approval"] is True
    assert first.evaluation_artifact_id.startswith("evaluation_")
    assert first.candidate_artifact_fingerprint.startswith("sha256:")
    assert first.manifest_fingerprint.startswith("sha256:")
    registry.close()


def test_approved_evidence_manifest_rejects_unapproved_experiment():
    registry, experiment_id = setup_approved_registry()
    registry.record_event(
        experiment_id, "retired", actor="human_reviewer", note="Retired approved experiment.",
        occurred_at_utc=datetime(2024, 2, 5, tzinfo=UTC),
    )
    with pytest.raises(ValueError, match="requires an approved experiment"):
        build_approved_evidence_manifest(registry, experiment_id)
    registry.close()


def test_approved_evidence_manifest_rejects_tampered_artifact_payload():
    registry, experiment_id = setup_approved_registry()
    original_get = registry.get

    def tampered_get(requested_id):
        result = original_get(requested_id)
        result["evaluation_artifact"]["evidence"]["market_id"] = "btts"
        return result

    registry.get = tampered_get
    with pytest.raises(ValueError, match="content does not match"):
        build_approved_evidence_manifest(registry, experiment_id)
    registry.close()


def test_approved_evidence_manifest_rejects_inconsistent_candidate_identity():
    registry, experiment_id = setup_approved_registry()
    original_get = registry.get

    def mismatched_get(requested_id):
        result = original_get(requested_id)
        result["candidate_id"] = "strategy_wrong"
        return result

    registry.get = mismatched_get
    with pytest.raises(ValueError, match="candidate identity"):
        build_approved_evidence_manifest(registry, experiment_id)
    registry.close()
