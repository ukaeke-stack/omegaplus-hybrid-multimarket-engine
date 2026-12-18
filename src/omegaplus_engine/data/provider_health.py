"""Provider incident lifecycle and explicit, evidence-backed recovery decisions.

This module consumes operational observations from source_provenance. It does not
change source_registry, perform retries, or enable/reactivate providers. A
quarantined provider remains quarantined until a separate reviewer supplies
recovery approval and evidence references.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Iterable

from omegaplus_engine.data.source_provenance import (
    ProviderObservation,
    RetrievalOutcome,
    score_provider_reliability,
)


class ProviderHealthState(str, Enum):
    UNKNOWN = "unknown"
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    QUARANTINED = "quarantined"
    RECOVERY_PENDING = "recovery_pending"
    RECOVERED_REVIEWED = "recovered_reviewed"


class IncidentKind(str, Enum):
    TRANSIENT_FAILURE = "transient_failure"
    PERMANENT_FAILURE = "permanent_failure"
    SCHEMA_FAILURE = "schema_failure"
    DATA_CONFLICT = "data_conflict"


@dataclass(frozen=True, slots=True)
class ProviderIncident:
    """Immutable, deduplicable incident event associated with one source."""

    incident_id: str
    source_id: str
    kind: IncidentKind
    occurred_at_utc: datetime
    evidence_ref: str
    detail_code: str

    def __post_init__(self) -> None:
        for field in ("incident_id", "source_id", "evidence_ref", "detail_code"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty")
        if self.occurred_at_utc.tzinfo is None or self.occurred_at_utc.utcoffset() is None:
            raise ValueError("occurred_at_utc must be timezone-aware")


@dataclass(frozen=True, slots=True)
class RecoveryApproval:
    """Explicit human review evidence; never inferred from successful polling."""

    source_id: str
    approved_at_utc: datetime
    reviewer_ref: str
    recovery_evidence_ref: str
    consecutive_successes: int

    def __post_init__(self) -> None:
        for field in ("source_id", "reviewer_ref", "recovery_evidence_ref"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty")
        if self.approved_at_utc.tzinfo is None or self.approved_at_utc.utcoffset() is None:
            raise ValueError("approved_at_utc must be timezone-aware")
        if isinstance(self.consecutive_successes, bool) or not isinstance(self.consecutive_successes, int) or self.consecutive_successes < 1:
            raise ValueError("consecutive_successes must be a positive integer")


def incident_fingerprint(incidents: Iterable[ProviderIncident]) -> str:
    """Stable SHA-256 digest; duplicate incident IDs are rejected."""
    rows = []
    ids = set()
    for item in incidents:
        if not isinstance(item, ProviderIncident):
            raise TypeError("incidents must contain ProviderIncident values")
        if item.incident_id in ids:
            raise ValueError("duplicate incident_id")
        ids.add(item.incident_id)
        rows.append({
            "incident_id": item.incident_id,
            "source_id": item.source_id,
            "kind": item.kind.value,
            "occurred_at_utc": item.occurred_at_utc.astimezone(timezone.utc).isoformat(),
            "evidence_ref": item.evidence_ref,
            "detail_code": item.detail_code,
        })
    encoded = json.dumps(sorted(rows, key=lambda row: row["incident_id"]),
                         sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def assess_provider_health(
    observations: Iterable[ProviderObservation],
    incidents: Iterable[ProviderIncident] = (),
    *,
    minimum_observations: int = 20,
    degraded_success_rate_below: float = 0.95,
) -> dict[str, dict]:
    """Combine provenance reliability and incident signals into fail-closed health.

    Conflicts/schema errors quarantine only when the existing reliability gate
    reaches its minimum sample. A recorded permanent failure marks the source
    degraded. This is an assessment, not a command to alter provider access.
    """
    if (isinstance(degraded_success_rate_below, bool)
            or not isinstance(degraded_success_rate_below, (int, float))
            or not 0 <= degraded_success_rate_below <= 1):
        raise ValueError("degraded_success_rate_below must be between zero and one")
    rows = tuple(observations)
    incident_rows = tuple(incidents)
    if any(not isinstance(item, ProviderIncident) for item in incident_rows):
        raise TypeError("incidents must contain ProviderIncident values")
    incident_ids = [item.incident_id for item in incident_rows]
    if len(incident_ids) != len(set(incident_ids)):
        raise ValueError("duplicate incident_id")
    report = score_provider_reliability(rows, minimum_observations=minimum_observations)
    incidents_by_source: dict[str, list[ProviderIncident]] = {}
    for incident in incident_rows:
        if not isinstance(incident, ProviderIncident):
            raise TypeError("incidents must contain ProviderIncident values")
        incidents_by_source.setdefault(incident.source_id, []).append(incident)
    for source_id in sorted(set(report) | set(incidents_by_source)):
        metrics = report.get(source_id, {
            "observation_count": 0, "success_rate": None, "reliability_score": None,
            "status": "insufficient_observations", "quarantine_reasons": [],
        })
        source_incidents = incidents_by_source.get(source_id, [])
        kinds = {item.kind for item in source_incidents}
        if metrics["status"] == "quarantined" or IncidentKind.SCHEMA_FAILURE in kinds or IncidentKind.DATA_CONFLICT in kinds:
            state = ProviderHealthState.QUARANTINED
        elif metrics["observation_count"] == 0:
            state = ProviderHealthState.UNKNOWN
        elif metrics["status"] == "insufficient_observations":
            state = ProviderHealthState.UNKNOWN
        elif metrics["success_rate"] < degraded_success_rate_below or IncidentKind.PERMANENT_FAILURE in kinds:
            state = ProviderHealthState.DEGRADED
        else:
            state = ProviderHealthState.HEALTHY
        metrics = dict(metrics)
        metrics.update({
            "health_state": state.value,
            "incident_count": len(source_incidents),
            "incident_ids": sorted(item.incident_id for item in source_incidents),
            "access_change_performed": False,
        })
        report[source_id] = metrics
    return report


def validate_recovery(
    current_state: ProviderHealthState,
    approval: RecoveryApproval,
    *,
    source_id: str,
    required_consecutive_successes: int = 5,
) -> dict:
    """Validate source-bound recovery evidence without changing provider state."""
    if not isinstance(current_state, ProviderHealthState):
        raise TypeError("current_state must be ProviderHealthState")
    if not isinstance(approval, RecoveryApproval):
        raise TypeError("approval must be RecoveryApproval")
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("source_id must be non-empty")
    if approval.source_id != source_id:
        raise ValueError("recovery approval source_id does not match assessed provider")
    if isinstance(required_consecutive_successes, bool) or not isinstance(required_consecutive_successes, int) or required_consecutive_successes < 1:
        raise ValueError("required_consecutive_successes must be a positive integer")
    if current_state not in {ProviderHealthState.QUARANTINED, ProviderHealthState.DEGRADED,
                             ProviderHealthState.RECOVERY_PENDING}:
        raise ValueError("recovery review requires a degraded or quarantined provider")
    approved = approval.consecutive_successes >= required_consecutive_successes
    return {
        "source_id": approval.source_id,
        "approved": approved,
        "resulting_health_state": (
            ProviderHealthState.RECOVERED_REVIEWED.value if approved
            else ProviderHealthState.RECOVERY_PENDING.value
        ),
        "reviewer_ref": approval.reviewer_ref,
        "recovery_evidence_ref": approval.recovery_evidence_ref,
        "consecutive_successes": approval.consecutive_successes,
        "required_consecutive_successes": required_consecutive_successes,
        "access_change_performed": False,
        "next_action": "separate_authorized_registry_change_required" if approved
                       else "collect_more_verified_successes_and_repeat_review",
    }
