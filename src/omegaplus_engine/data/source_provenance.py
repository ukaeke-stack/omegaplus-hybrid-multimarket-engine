"""Auditable source provenance, reliability diagnostics and fail-closed quarantine.

This module records evidence about provider observations. It does not authenticate
a provider merely because a source_id exists, grant legal permissions, or perform
network retries. Callers must supply evidence and honor the returned quarantine.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
from typing import Iterable


class EvidenceState(str, Enum):
    UNKNOWN = "unknown"
    DOCUMENTED = "documented"
    VERIFIED = "verified"


class PermissionState(str, Enum):
    UNKNOWN = "unknown"
    REVIEWED_ALLOWED = "reviewed_allowed"
    RESTRICTED = "restricted"


class RetrievalOutcome(str, Enum):
    SUCCESS = "success"
    TRANSIENT_ERROR = "transient_error"
    PERMANENT_ERROR = "permanent_error"
    SCHEMA_ERROR = "schema_error"
    CONFLICT = "conflict"


@dataclass(frozen=True, slots=True)
class SourceProvenance:
    """Immutable evidence receipt for one provider retrieval."""

    source_id: str
    provider_record_id: str
    retrieved_at_utc: datetime
    payload_sha256: str
    endpoint_ref: str
    identity_state: EvidenceState = EvidenceState.UNKNOWN
    identity_evidence_ref: str | None = None
    permission_state: PermissionState = PermissionState.UNKNOWN
    permission_evidence_ref: str | None = None
    retrieval_id: str = ""

    def __post_init__(self) -> None:
        for field in ("source_id", "provider_record_id", "endpoint_ref"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty")
        if self.retrieved_at_utc.tzinfo is None or self.retrieved_at_utc.utcoffset() is None:
            raise ValueError("retrieved_at_utc must be timezone-aware")
        if len(self.payload_sha256) != 64 or any(c not in "0123456789abcdef" for c in self.payload_sha256):
            raise ValueError("payload_sha256 must be a lowercase SHA-256 hex digest")
        if self.identity_state == EvidenceState.VERIFIED and not self.identity_evidence_ref:
            raise ValueError("verified provider identity requires identity_evidence_ref")
        if self.permission_state == PermissionState.REVIEWED_ALLOWED and not self.permission_evidence_ref:
            raise ValueError("reviewed permission requires permission_evidence_ref")
        if self.retrieval_id and not self.retrieval_id.strip():
            raise ValueError("retrieval_id cannot be whitespace")

    @classmethod
    def from_payload(
        cls, *, source_id: str, provider_record_id: str,
        retrieved_at_utc: datetime, payload: bytes, endpoint_ref: str,
        identity_state: EvidenceState = EvidenceState.UNKNOWN,
        identity_evidence_ref: str | None = None,
        permission_state: PermissionState = PermissionState.UNKNOWN,
        permission_evidence_ref: str | None = None,
    ) -> "SourceProvenance":
        if not isinstance(payload, bytes):
            raise TypeError("payload must be bytes so its exact retrieved representation is hashed")
        return cls(
            source_id=source_id, provider_record_id=provider_record_id,
            retrieved_at_utc=retrieved_at_utc, payload_sha256=hashlib.sha256(payload).hexdigest(),
            endpoint_ref=endpoint_ref, identity_state=identity_state,
            identity_evidence_ref=identity_evidence_ref, permission_state=permission_state,
            permission_evidence_ref=permission_evidence_ref,
        )

    def to_dict(self) -> dict:
        result = asdict(self)
        result["retrieved_at_utc"] = self.retrieved_at_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        result["identity_state"] = self.identity_state.value
        result["permission_state"] = self.permission_state.value
        return result


@dataclass(frozen=True, slots=True)
class ProviderObservation:
    """One retrieval outcome used for reliability diagnostics."""

    source_id: str
    observed_at_utc: datetime
    outcome: RetrievalOutcome
    latency_ms: float | None = None

    def __post_init__(self) -> None:
        if not self.source_id.strip():
            raise ValueError("source_id must be non-empty")
        if self.observed_at_utc.tzinfo is None or self.observed_at_utc.utcoffset() is None:
            raise ValueError("observed_at_utc must be timezone-aware")
        if self.latency_ms is not None and (
            isinstance(self.latency_ms, bool) or not math.isfinite(self.latency_ms) or self.latency_ms < 0
        ):
            raise ValueError("latency_ms must be a finite non-negative number")


def score_provider_reliability(
    observations: Iterable[ProviderObservation], *, minimum_observations: int = 20,
    quarantine_conflict_rate: float = 0.10, quarantine_schema_error_rate: float = 0.10,
) -> dict[str, dict]:
    """Score observed operational quality; small samples remain unscored.

    Score = 100 * (0.50 success + 0.25 schema-valid + 0.25 conflict-free).
    It is not a measure of legal permission, provider authenticity, or predictive
    correctness. Quarantine is triggered by excessive schema/conflict rates.
    """
    if isinstance(minimum_observations, bool) or not isinstance(minimum_observations, int) or minimum_observations < 1:
        raise ValueError("minimum_observations must be a positive integer")
    for name, value in (("quarantine_conflict_rate", quarantine_conflict_rate),
                        ("quarantine_schema_error_rate", quarantine_schema_error_rate)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError(f"{name} must be between zero and one")
    grouped: dict[str, list[ProviderObservation]] = {}
    for item in observations:
        if not isinstance(item, ProviderObservation):
            raise TypeError("observations must contain ProviderObservation values")
        grouped.setdefault(item.source_id, []).append(item)

    report = {}
    for source_id, rows in sorted(grouped.items()):
        count = len(rows)
        successes = sum(r.outcome == RetrievalOutcome.SUCCESS for r in rows)
        schema_errors = sum(r.outcome == RetrievalOutcome.SCHEMA_ERROR for r in rows)
        conflicts = sum(r.outcome == RetrievalOutcome.CONFLICT for r in rows)
        success_rate = successes / count
        schema_error_rate = schema_errors / count
        conflict_rate = conflicts / count
        enough = count >= minimum_observations
        score = round(100 * (0.50 * success_rate + 0.25 * (1 - schema_error_rate) + 0.25 * (1 - conflict_rate)), 2) if enough else None
        quarantine_reasons = []
        if enough and schema_error_rate > quarantine_schema_error_rate:
            quarantine_reasons.append("schema_error_rate_exceeded")
        if enough and conflict_rate > quarantine_conflict_rate:
            quarantine_reasons.append("conflict_rate_exceeded")
        report[source_id] = {
            "observation_count": count, "success_rate": round(success_rate, 4),
            "schema_error_rate": round(schema_error_rate, 4),
            "conflict_rate": round(conflict_rate, 4),
            "mean_latency_ms": round(sum(r.latency_ms for r in rows if r.latency_ms is not None) /
                                     max(1, sum(r.latency_ms is not None for r in rows)), 2),
            "reliability_score": score,
            "status": "insufficient_observations" if not enough else ("quarantined" if quarantine_reasons else "monitored"),
            "quarantine_reasons": quarantine_reasons,
            "score_semantics": "operational_quality_only_not_authenticity_or_prediction_accuracy",
        }
    return report


def retry_plan(outcome: RetrievalOutcome, *, attempt: int, max_retries: int = 3,
               base_delay_seconds: float = 2.0, max_delay_seconds: float = 60.0) -> dict:
    """Return a bounded retry instruction; never sleeps or performs network I/O."""
    if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
        raise ValueError("attempt must be a positive integer")
    if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 0:
        raise ValueError("max_retries must be a non-negative integer")
    if not math.isfinite(base_delay_seconds) or base_delay_seconds < 0:
        raise ValueError("base_delay_seconds must be finite and non-negative")
    if not math.isfinite(max_delay_seconds) or max_delay_seconds < 0:
        raise ValueError("max_delay_seconds must be finite and non-negative")
    retryable = outcome == RetrievalOutcome.TRANSIENT_ERROR
    should_retry = retryable and attempt <= max_retries
    delay = min(max_delay_seconds, base_delay_seconds * (2 ** (attempt - 1))) if should_retry else 0
    return {
        "retry": should_retry, "next_attempt": attempt + 1 if should_retry else None,
        "delay_seconds": delay,
        "action": "retry_with_backoff" if should_retry else (
            "stop_and_quarantine_record" if outcome in {RetrievalOutcome.SCHEMA_ERROR, RetrievalOutcome.CONFLICT}
            else "stop_and_raise_or_review"
        ),
    }


def provenance_fingerprint(receipts: Iterable[SourceProvenance]) -> str:
    """Create a deterministic fingerprint over a sorted set of immutable receipts."""
    rows = [r.to_dict() for r in receipts]
    keys = [(r["source_id"], r["provider_record_id"], r["retrieved_at_utc"], r["payload_sha256"]) for r in rows]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate provenance receipt identity")
    encoded = json.dumps(sorted(rows, key=lambda r: (r["source_id"], r["provider_record_id"], r["retrieved_at_utc"], r["payload_sha256"])),
                         sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()
