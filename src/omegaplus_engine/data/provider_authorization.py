"""Explicit, time-bounded provider-rights authorization for data collection.

This contract is a local policy gate. It does not interpret provider terms,
create a licence, or replace legal review. A human-approved reference must
identify the actual written permission and its permitted use scopes.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

AuthorizationPurpose = Literal[
    "collection", "retention", "model_training", "product_display", "redistribution"
]
_PURPOSES = frozenset({
    "collection", "retention", "model_training", "product_display", "redistribution"
})


def _aware_utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _required_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


@dataclass(frozen=True, slots=True)
class ProviderAuthorization:
    """Human-reviewed provider and underlying-data permission record."""

    source_name: str
    approval_reference: str
    rights_review_reference: str
    terms_version: str
    effective_from_utc: datetime
    effective_until_utc: datetime
    approved_competitions: frozenset[str]
    permitted_purposes: frozenset[AuthorizationPurpose]
    reviewer_id: str
    reviewed_at_utc: datetime

    def __post_init__(self) -> None:
        for field in (
            "source_name", "approval_reference", "rights_review_reference",
            "terms_version", "reviewer_id",
        ):
            object.__setattr__(self, field, _required_text(getattr(self, field), field))
        start = _aware_utc(self.effective_from_utc, "effective_from_utc")
        end = _aware_utc(self.effective_until_utc, "effective_until_utc")
        reviewed = _aware_utc(self.reviewed_at_utc, "reviewed_at_utc")
        if end <= start:
            raise ValueError("effective_until_utc must be later than effective_from_utc")
        if reviewed > start:
            raise ValueError("authorization cannot become effective before it was reviewed")
        object.__setattr__(self, "effective_from_utc", start)
        object.__setattr__(self, "effective_until_utc", end)
        object.__setattr__(self, "reviewed_at_utc", reviewed)

        if not isinstance(self.approved_competitions, frozenset) or not self.approved_competitions:
            raise ValueError("approved_competitions must be a non-empty frozenset")
        if any(not isinstance(item, str) or not item.strip() for item in self.approved_competitions):
            raise ValueError("approved_competitions must contain non-empty strings")
        if not isinstance(self.permitted_purposes, frozenset) or not self.permitted_purposes:
            raise ValueError("permitted_purposes must be a non-empty frozenset")
        if not self.permitted_purposes <= _PURPOSES:
            raise ValueError("permitted_purposes contains an unsupported purpose")

    def authorize(
        self, *, source_name: str, competition: str,
        purpose: AuthorizationPurpose, at_utc: datetime,
    ) -> None:
        """Raise PermissionError unless this exact source/use is in scope."""
        at = _aware_utc(at_utc, "at_utc")
        if source_name != self.source_name:
            raise PermissionError("authorization source does not match provider")
        if competition not in self.approved_competitions and "*" not in self.approved_competitions:
            raise PermissionError("competition is outside the approved rights scope")
        if purpose not in _PURPOSES or purpose not in self.permitted_purposes:
            raise PermissionError("requested data use is outside the approved rights scope")
        if not self.effective_from_utc <= at < self.effective_until_utc:
            raise PermissionError("provider authorization is not effective at this time")
