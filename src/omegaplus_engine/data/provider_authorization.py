"""Explicit, time-bounded provider-rights authorization for data collection.

This contract is a local policy gate. It does not interpret provider terms,
create a licence, or replace legal review. A human-approved reference must
identify the actual written permission and its permitted use scopes.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from datetime import datetime, timezone
import json
from pathlib import Path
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
        competitions = frozenset(item.strip() for item in self.approved_competitions)
        if len(competitions) != len(self.approved_competitions):
            raise ValueError("approved_competitions contains duplicate normalized scopes")
        object.__setattr__(self, "approved_competitions", competitions)
        if not isinstance(self.permitted_purposes, frozenset) or not self.permitted_purposes:
            raise ValueError("permitted_purposes must be a non-empty frozenset")
        if any(not isinstance(item, str) for item in self.permitted_purposes):
            raise ValueError("permitted_purposes must contain strings")
        if not self.permitted_purposes <= _PURPOSES:
            raise ValueError("permitted_purposes contains an unsupported purpose")

    @property
    def authorization_fingerprint(self) -> str:
        """Stable digest of the complete reviewed authorization record."""
        canonical = {
            "source_name": self.source_name,
            "approval_reference": self.approval_reference,
            "rights_review_reference": self.rights_review_reference,
            "terms_version": self.terms_version,
            "effective_from_utc": self.effective_from_utc.isoformat(),
            "effective_until_utc": self.effective_until_utc.isoformat(),
            "approved_competitions": sorted(self.approved_competitions),
            "permitted_purposes": sorted(self.permitted_purposes),
            "reviewer_id": self.reviewer_id,
            "reviewed_at_utc": self.reviewed_at_utc.isoformat(),
        }
        encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def authorize(
        self, *, source_name: str, competition: str,
        purpose: AuthorizationPurpose, at_utc: datetime,
    ) -> None:
        """Raise PermissionError unless this exact source/use is in scope."""
        at = _aware_utc(at_utc, "at_utc")
        if not isinstance(source_name, str) or not source_name.strip():
            raise PermissionError("provider source name must be non-empty")
        if not isinstance(competition, str) or not competition.strip():
            raise PermissionError("competition scope must be non-empty")
        if source_name.strip() != self.source_name:
            raise PermissionError("authorization source does not match provider")
        competition = competition.strip()
        if competition not in self.approved_competitions and "*" not in self.approved_competitions:
            raise PermissionError("competition is outside the approved rights scope")
        if not isinstance(purpose, str) or purpose not in _PURPOSES:
            raise PermissionError("requested data use must be a supported purpose")
        if purpose not in self.permitted_purposes:
            raise PermissionError("requested data use is outside the approved rights scope")
        if not self.effective_from_utc <= at < self.effective_until_utc:
            raise PermissionError("provider authorization is not effective at this time")


def load_provider_authorization(
    path: str | Path, *, expected_source_name: str
) -> ProviderAuthorization:
    """Load a human-reviewed authorization record from a local JSON file.

    This validates record structure and provider identity; it does not verify
    that the referenced permission is genuine. That remains a human review task.
    """
    if not isinstance(expected_source_name, str) or not expected_source_name.strip():
        raise ValueError("expected_source_name must be non-empty")
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("provider authorization file could not be read as valid JSON") from exc
    if not isinstance(raw, dict):
        raise ValueError("provider authorization file must contain a JSON object")
    required = {
        "source_name", "approval_reference", "rights_review_reference", "terms_version",
        "effective_from_utc", "effective_until_utc", "approved_competitions",
        "permitted_purposes", "reviewer_id", "reviewed_at_utc",
    }
    if set(raw) != required:
        raise ValueError("provider authorization file has missing or unexpected fields")
    if raw.get("source_name") != expected_source_name:
        raise ValueError("provider authorization file names a different provider")
    for field in ("effective_from_utc", "effective_until_utc", "reviewed_at_utc"):
        value = raw.get(field)
        if not isinstance(value, str):
            raise ValueError(f"{field} must be an ISO-8601 timestamp string")
        try:
            raw[field] = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    competitions = raw.get("approved_competitions")
    purposes = raw.get("permitted_purposes")
    if not isinstance(competitions, list) or not all(isinstance(x, str) for x in competitions):
        raise ValueError("approved_competitions must be a JSON string array")
    if not isinstance(purposes, list) or not all(isinstance(x, str) for x in purposes):
        raise ValueError("permitted_purposes must be a JSON string array")
    raw["approved_competitions"] = frozenset(competitions)
    raw["permitted_purposes"] = frozenset(purposes)
    try:
        return ProviderAuthorization(**raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"provider authorization record is invalid: {exc}") from exc
