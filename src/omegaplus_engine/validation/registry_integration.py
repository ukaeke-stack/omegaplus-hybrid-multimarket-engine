"""Bridge Over 2.5 quality-gate reports into the append-only experiment registry."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from omegaplus_engine.strategy.contracts import FoldComparison
from omegaplus_engine.strategy.registry import ExperimentRegistry


def record_over25_gate_in_registry(
    registry: ExperimentRegistry,
    experiment_id: str,
    gate_evidence: Mapping[str, Any],
    *,
    candidate_artifact_sha256: str,
    dataset_sha256: str,
    recorded_at_utc: datetime,
) -> dict[str, str]:
    """Persist every fold and the complete report, then mark the experiment evaluated.

    The experiment must pre-register exactly one benchmark named
    'availability_safe_base_rate'. A failed quality gate is still recorded as
    evaluated; it is never approved by this adapter.
    """
    if not isinstance(registry, ExperimentRegistry):
        raise ValueError("registry must be an ExperimentRegistry")
    if recorded_at_utc.tzinfo is None or recorded_at_utc.utcoffset() is None:
        raise ValueError("recorded_at_utc must be timezone-aware")
    snapshot = registry.get(experiment_id)
    manifest = snapshot["manifest"]
    if snapshot["status"] != "proposed":
        raise ValueError("only proposed experiments can receive gate evidence")
    if snapshot["market_id"] != "over_2_5":
        raise ValueError("registry experiment must target over_2_5")
    if manifest["dataset_fingerprint"] not in {dataset_sha256, "sha256:" + dataset_sha256}:
        raise ValueError("gate dataset digest does not match the frozen experiment manifest")
    if manifest["candidate"]["market_id"] != "over_2_5":
        raise ValueError("candidate manifest market does not match Over 2.5")
    if manifest["benchmark_ids"] != ["availability_safe_base_rate"]:
        raise ValueError("experiment must pre-register only availability_safe_base_rate")
    if gate_evidence.get("market") != "over_2_5_goals":
        raise ValueError("gate evidence market must be over_2_5_goals")
    if gate_evidence.get("candidate_artifact_sha256") != candidate_artifact_sha256:
        raise ValueError("candidate artifact digest mismatch")
    if gate_evidence.get("dataset_sha256") != dataset_sha256:
        raise ValueError("dataset digest mismatch")
    if gate_evidence.get("lifecycle_status") != "research_only":
        raise ValueError("gate evidence must remain research_only")
    if gate_evidence.get("promotion_eligible") is not False or gate_evidence.get("deployment_authorized") is not False:
        raise ValueError("gate evidence cannot authorize promotion or deployment")
    evidence_sha = gate_evidence.get("evidence_sha256")
    if not isinstance(evidence_sha, str) or len(evidence_sha) != 64:
        raise ValueError("gate evidence must include its SHA-256 fingerprint")
    windows = gate_evidence.get("windows")
    if not isinstance(windows, list) or len(windows) != len(manifest["evaluation_windows"]):
        raise ValueError("gate evidence window count must match the frozen experiment manifest")

    comparisons = []
    for index, window in enumerate(windows):
        expected = manifest["evaluation_windows"][index]
        if window["window_start_utc"] != expected["start_utc"] and window["window_start_utc"] != expected["start_utc"].replace("Z", "+00:00"):
            raise ValueError("gate window start differs from frozen experiment manifest")
        if window["window_end_utc"] != expected["end_utc"] and window["window_end_utc"] != expected["end_utc"].replace("Z", "+00:00"):
            raise ValueError("gate window end differs from frozen experiment manifest")
        comparisons.append(FoldComparison(
            fold_index=index,
            benchmark_id="availability_safe_base_rate",
            sample_size=window["sample_size"],
            candidate_log_loss=window["candidate_log_loss"],
            candidate_brier_score=window["candidate_brier_score"],
            benchmark_log_loss=window["baseline_log_loss"],
            benchmark_brier_score=window["baseline_brier_score"],
            evaluated_at_utc=recorded_at_utc.astimezone(timezone.utc),
        ))

    stored_evidence = dict(gate_evidence)
    stored_evidence["evidence_fingerprint"] = "sha256:" + evidence_sha
    artifact_id = registry.record_evaluation_artifact(
        experiment_id, stored_evidence, recorded_at_utc=recorded_at_utc
    )
    comparison_ids = [
        registry.record_fold_comparison(experiment_id, item) for item in comparisons
    ]
    event_id = registry.record_event(
        experiment_id, "evaluated", actor="validation-gate",
        note=("Over 2.5 research quality gate passed" if gate_evidence.get("research_quality_gate_passed")
              else "Over 2.5 research quality gate failed; retained evidence"),
        occurred_at_utc=recorded_at_utc,
    )
    return {"evaluation_artifact_id": artifact_id, "event_id": event_id,
            "comparison_ids": ",".join(comparison_ids)}
