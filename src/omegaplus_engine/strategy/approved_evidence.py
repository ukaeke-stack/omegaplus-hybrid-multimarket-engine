"""Verified immutable manifests for human-approved research evidence."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any, Mapping

from omegaplus_engine.strategy.registry import ExperimentRegistry


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha256(value: Any) -> str:
    return "sha256:" + hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ApprovedEvidenceManifest:
    """Content-addressed reference to one evaluated artifact and its human approval.

    This manifest proves which immutable research artifact was approved. It does
    not authorize champion promotion, deployment, or wagering.
    """

    experiment_id: str
    candidate_id: str
    market_id: str
    experiment_manifest_fingerprint: str
    candidate_artifact_fingerprint: str
    evaluation_artifact_id: str
    evidence_fingerprint: str
    approval_event_id: str
    approved_by: str
    approved_at_utc: str
    manifest_fingerprint: str

    def to_dict(self) -> dict[str, str]:
        return {
            "experiment_id": self.experiment_id,
            "candidate_id": self.candidate_id,
            "market_id": self.market_id,
            "experiment_manifest_fingerprint": self.experiment_manifest_fingerprint,
            "candidate_artifact_fingerprint": self.candidate_artifact_fingerprint,
            "evaluation_artifact_id": self.evaluation_artifact_id,
            "evidence_fingerprint": self.evidence_fingerprint,
            "approval_event_id": self.approval_event_id,
            "approved_by": self.approved_by,
            "approved_at_utc": self.approved_at_utc,
            "manifest_fingerprint": self.manifest_fingerprint,
        }


def build_approved_evidence_manifest(
    registry: ExperimentRegistry, experiment_id: str
) -> ApprovedEvidenceManifest:
    """Build a deterministic manifest only for a human-approved registered artifact."""
    if not isinstance(registry, ExperimentRegistry):
        raise ValueError("registry must be an ExperimentRegistry")
    if not isinstance(experiment_id, str) or not experiment_id.strip():
        raise ValueError("experiment_id must be non-empty")

    stored = registry.get(experiment_id)
    if stored.get("status") != "approved":
        raise ValueError("approved evidence manifest requires an approved experiment")

    events = stored.get("events")
    if not isinstance(events, list) or not events:
        raise ValueError("approved experiment is missing its lifecycle events")
    approval = next((event for event in reversed(events) if event.get("status") == "approved"), None)
    if not isinstance(approval, Mapping):
        raise ValueError("approved experiment is missing its human approval event")
    if approval.get("human_approval") is not True:
        raise ValueError("approval event is missing its persisted human-approval marker")
    approver = approval.get("actor")
    if not isinstance(approver, str) or not approver.strip() or approver.strip().casefold() == "system":
        raise ValueError("approved evidence must have a named human approver")

    manifest = stored.get("manifest")
    if not isinstance(manifest, Mapping):
        raise ValueError("registered experiment is missing its immutable manifest")
    candidate = manifest.get("candidate")
    if not isinstance(candidate, Mapping):
        raise ValueError("registered experiment is missing its candidate manifest")
    candidate_id = candidate.get("candidate_id")
    market_id = candidate.get("market_id")
    if (not isinstance(candidate_id, str) or not candidate_id.strip()
            or stored.get("candidate_id") != candidate_id
            or stored.get("market_id") != market_id):
        raise ValueError("candidate identity does not match the registered experiment")

    artifact = stored.get("evaluation_artifact")
    if not isinstance(artifact, Mapping) or not isinstance(artifact.get("evidence"), Mapping):
        raise ValueError("approved evidence requires a persisted evaluation artifact")
    evidence = artifact["evidence"]
    evidence_fingerprint = artifact.get("evidence_fingerprint")
    if (not isinstance(evidence_fingerprint, str) or not evidence_fingerprint.startswith("sha256:")
            or evidence.get("evidence_fingerprint") != evidence_fingerprint):
        raise ValueError("evaluation evidence fingerprint is missing or inconsistent")

    expected_artifact_id = "evaluation_" + hashlib.sha256(
        _canonical({"experiment_id": experiment_id, "evidence": evidence}).encode("utf-8")
    ).hexdigest()[:24]
    if artifact.get("artifact_id") != expected_artifact_id:
        raise ValueError("evaluation artifact content does not match its immutable artifact ID")
    if evidence.get("candidate_id") not in (None, candidate_id):
        raise ValueError("evaluation evidence belongs to a different candidate")
    if evidence.get("market_id") not in (None, market_id):
        raise ValueError("evaluation evidence belongs to a different market")

    approval_event_id = approval.get("event_id")
    approved_at = approval.get("occurred_at_utc")
    if not isinstance(approval_event_id, str) or not approval_event_id.strip():
        raise ValueError("human approval event is missing its immutable event ID")
    if not isinstance(approved_at, str) or not approved_at.strip():
        raise ValueError("human approval event is missing its timestamp")

    payload = {
        "experiment_id": experiment_id,
        "candidate_id": candidate_id,
        "market_id": market_id,
        "experiment_manifest_fingerprint": _sha256(dict(manifest)),
        "candidate_artifact_fingerprint": _sha256(dict(candidate)),
        "evaluation_artifact_id": artifact["artifact_id"],
        "evidence_fingerprint": evidence_fingerprint,
        "approval_event_id": approval_event_id,
        "approved_by": approver.strip(),
        "approved_at_utc": approved_at,
    }
    fingerprint = _sha256(payload)
    return ApprovedEvidenceManifest(**payload, manifest_fingerprint=fingerprint)
