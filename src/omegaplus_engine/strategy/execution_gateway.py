"""Fail-closed gate for controlled, research-only execution of approved evidence."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json

from omegaplus_engine.strategy.approved_evidence import (
    ApprovedEvidenceManifest,
    build_approved_evidence_manifest,
)
from omegaplus_engine.strategy.registry import ExperimentRegistry


@dataclass(frozen=True, slots=True)
class ResearchExecutionPermit:
    """Immutable, narrowly scoped proof that current approved evidence was revalidated.

    A permit is not a scheduler, execution engine, champion-promotion approval,
    deployment credential, market-release decision, or wagering authorization.
    """

    experiment_id: str
    candidate_id: str
    market_id: str
    evidence_manifest_fingerprint: str
    scope: str
    permit_fingerprint: str

    def to_dict(self) -> dict[str, str]:
        return {
            "experiment_id": self.experiment_id,
            "candidate_id": self.candidate_id,
            "market_id": self.market_id,
            "evidence_manifest_fingerprint": self.evidence_manifest_fingerprint,
            "scope": self.scope,
            "permit_fingerprint": self.permit_fingerprint,
        }


def authorize_approved_research_execution(
    registry: ExperimentRegistry,
    manifest: ApprovedEvidenceManifest,
    *,
    scope: str = "controlled_research_replay",
) -> ResearchExecutionPermit:
    """Re-resolve approved evidence at the execution boundary and issue a research permit.

    Caller-supplied manifest fields are never trusted as authority: the registry
    is queried again, and the entire immutable manifest must compare equal.
    Retired/rejected/stale evidence fails closed through the canonical builder.
    """
    if not isinstance(registry, ExperimentRegistry):
        raise ValueError("registry must be an ExperimentRegistry")
    if not isinstance(manifest, ApprovedEvidenceManifest):
        raise ValueError("manifest must be an ApprovedEvidenceManifest")
    if scope != "controlled_research_replay":
        raise ValueError("unsupported research execution scope")

    current = build_approved_evidence_manifest(registry, manifest.experiment_id)
    if current != manifest:
        raise ValueError("approved evidence manifest is stale or does not match registry state")

    payload = {
        "experiment_id": current.experiment_id,
        "candidate_id": current.candidate_id,
        "market_id": current.market_id,
        "evidence_manifest_fingerprint": current.manifest_fingerprint,
        "scope": scope,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    fingerprint = "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return ResearchExecutionPermit(**payload, permit_fingerprint=fingerprint)
