"""Immutable human-governance approval records for model value analysis."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class ModelValueApproval:
    """Approval bound to exact model, market and prediction data provenance.

    The approver/evidence reference must be authenticated by an external
    governance process; persistence provides auditability, not a signature.
    """

    approval_id: str
    model_id: str
    model_version: str
    market_id: str
    dataset_fingerprint: str
    feature_version: str
    evidence_reference: str
    approver_id: str
    approved_at_utc: datetime
    effective_from_utc: datetime
    expires_at_utc: datetime | None = None

    def __post_init__(self) -> None:
        for name in ("approval_id", "model_id", "model_version", "market_id",
                     "dataset_fingerprint", "feature_version", "evidence_reference", "approver_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        approved = _utc(self.approved_at_utc, "approved_at_utc")
        effective = _utc(self.effective_from_utc, "effective_from_utc")
        expires = _utc(self.expires_at_utc, "expires_at_utc") if self.expires_at_utc else None
        if effective < approved:
            raise ValueError("effective_from_utc cannot precede approval")
        if expires is not None and expires <= effective:
            raise ValueError("expires_at_utc must follow effective_from_utc")
        object.__setattr__(self, "approved_at_utc", approved)
        object.__setattr__(self, "effective_from_utc", effective)
        object.__setattr__(self, "expires_at_utc", expires)
