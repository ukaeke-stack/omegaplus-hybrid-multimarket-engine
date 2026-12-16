"""Immutable source-licence review decisions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

ReviewDecision = Literal["pending", "approved", "rejected"]


def _utc(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class SourceLicenceReview:
    """A recorded human/governance decision for one source and terms version."""

    review_id: str
    source_id: str
    decision: ReviewDecision
    terms_reference: str
    evidence_reference: str
    reviewer_id: str
    reviewed_at_utc: datetime
    effective_from_utc: datetime
    expires_at_utc: datetime | None = None

    def __post_init__(self) -> None:
        for field in ("review_id", "source_id", "terms_reference", "evidence_reference", "reviewer_id"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        if self.decision not in {"pending", "approved", "rejected"}:
            raise ValueError("decision must be pending, approved or rejected")
        reviewed = _utc(self.reviewed_at_utc, "reviewed_at_utc")
        effective = _utc(self.effective_from_utc, "effective_from_utc")
        expires = _utc(self.expires_at_utc, "expires_at_utc") if self.expires_at_utc else None
        if expires is not None and expires <= effective:
            raise ValueError("expires_at_utc must be later than effective_from_utc")
        if self.decision == "approved" and not self.evidence_reference.strip():
            raise ValueError("approved reviews require evidence_reference")
        object.__setattr__(self, "reviewed_at_utc", reviewed)
        object.__setattr__(self, "effective_from_utc", effective)
        object.__setattr__(self, "expires_at_utc", expires)
