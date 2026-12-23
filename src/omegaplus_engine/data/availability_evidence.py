"""Typed evidence records for point-in-time result and feature availability.

Evidence timestamps retain their semantics. An archive capture is an upper
bound on observed availability, not an exact first-publication timestamp.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re
from typing import Literal
from urllib.parse import urlparse

EvidenceClass = Literal[
    "EXPLICIT_PUBLISHED_AT",
    "ARCHIVE_CAPTURE_UPPER_BOUND",
    "PROVIDER_PROCESSED_AT_ONLY",
    "UNKNOWN",
]
EvidenceSubject = Literal["result", "feature_snapshot"]
ReviewStatus = Literal["pending", "verified", "rejected"]
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_EVIDENCE_CLASSES = {
    "EXPLICIT_PUBLISHED_AT",
    "ARCHIVE_CAPTURE_UPPER_BOUND",
    "PROVIDER_PROCESSED_AT_ONLY",
    "UNKNOWN",
}


def _utc(value: datetime | None, field: str, *, required: bool = False) -> datetime | None:
    if value is None:
        if required:
            raise ValueError(f"{field} is required")
        return None
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


@dataclass(frozen=True, slots=True)
class AvailabilityEvidence:
    """A single immutable evidence assertion for one result or feature snapshot.

    `review_status="verified"` means a human reviewer checked the evidence
    identity/content; it does not upgrade an archive timestamp into a
    first-publication timestamp.
    """

    evidence_id: str
    match_id: str
    subject: EvidenceSubject
    source_name: str
    source_url: str
    evidence_class: EvidenceClass
    retrieved_at_utc: datetime
    content_sha256: str
    parser_version: str
    sport_id: str | None = None
    review_status: ReviewStatus = "pending"
    source_published_at_utc: datetime | None = None
    archive_capture_at_utc: datetime | None = None
    provider_processed_at_utc: datetime | None = None
    reviewed_at_utc: datetime | None = None
    reviewer_id: str | None = None
    feature_snapshot_sha256: str | None = None
    observed_home_team: str | None = None
    observed_away_team: str | None = None
    observed_score: str | None = None

    def __post_init__(self) -> None:
        for field in ("evidence_id", "match_id", "source_name", "source_url", "parser_version"):
            _text(getattr(self, field), field)
        if self.sport_id is not None:
            _text(self.sport_id, "sport_id")
            from omegaplus_engine.sports.catalog import SPORTS
            try:
                SPORTS.get(self.sport_id)
            except KeyError as exc:
                raise ValueError(f"unknown sport_id {self.sport_id!r}") from exc
        if self.subject not in {"result", "feature_snapshot"}:
            raise ValueError("subject must be 'result' or 'feature_snapshot'")
        if self.evidence_class not in _EVIDENCE_CLASSES:
            raise ValueError("unsupported evidence_class")
        if self.review_status not in {"pending", "verified", "rejected"}:
            raise ValueError("review_status must be pending, verified, or rejected")
        parsed_url = urlparse(self.source_url)
        if parsed_url.scheme != "https" or not parsed_url.netloc or not parsed_url.hostname:
            raise ValueError("source_url must be an absolute HTTPS URL")
        if parsed_url.username is not None or parsed_url.password is not None:
            raise ValueError("source_url must not contain embedded credentials")
        if not isinstance(self.content_sha256, str) or not _SHA256.fullmatch(self.content_sha256):
            raise ValueError("content_sha256 must be a lowercase SHA-256 hex digest")

        retrieved = _utc(self.retrieved_at_utc, "retrieved_at_utc", required=True)
        published = _utc(self.source_published_at_utc, "source_published_at_utc")
        captured = _utc(self.archive_capture_at_utc, "archive_capture_at_utc")
        processed = _utc(self.provider_processed_at_utc, "provider_processed_at_utc")
        reviewed = _utc(self.reviewed_at_utc, "reviewed_at_utc")
        object.__setattr__(self, "retrieved_at_utc", retrieved)
        object.__setattr__(self, "source_published_at_utc", published)
        object.__setattr__(self, "archive_capture_at_utc", captured)
        object.__setattr__(self, "provider_processed_at_utc", processed)
        object.__setattr__(self, "reviewed_at_utc", reviewed)

        if self.evidence_class == "EXPLICIT_PUBLISHED_AT":
            if published is None:
                raise ValueError("EXPLICIT_PUBLISHED_AT requires source_published_at_utc")
            if published > retrieved:
                raise ValueError("source_published_at_utc cannot be after retrieval")
        elif published is not None:
            raise ValueError("source_published_at_utc is only valid for EXPLICIT_PUBLISHED_AT")

        if self.evidence_class == "ARCHIVE_CAPTURE_UPPER_BOUND":
            if captured is None:
                raise ValueError("ARCHIVE_CAPTURE_UPPER_BOUND requires archive_capture_at_utc")
            if captured > retrieved:
                raise ValueError("archive_capture_at_utc cannot be after retrieval")
        elif captured is not None:
            raise ValueError("archive_capture_at_utc is only valid for ARCHIVE_CAPTURE_UPPER_BOUND")

        if self.evidence_class == "PROVIDER_PROCESSED_AT_ONLY":
            if processed is None:
                raise ValueError("PROVIDER_PROCESSED_AT_ONLY requires provider_processed_at_utc")
            if processed > retrieved:
                raise ValueError("provider_processed_at_utc cannot be after retrieval")
        elif processed is not None:
            raise ValueError("provider_processed_at_utc is only valid for PROVIDER_PROCESSED_AT_ONLY")

        if self.review_status == "verified":
            if reviewed is None or not isinstance(self.reviewer_id, str) or not self.reviewer_id.strip():
                raise ValueError("verified evidence requires reviewed_at_utc and reviewer_id")
            if reviewed < retrieved:
                raise ValueError("reviewed_at_utc cannot be before evidence retrieval")
            if self.subject == "result":
                for field in ("observed_home_team", "observed_away_team", "observed_score"):
                    _text(getattr(self, field), field)
                if self.observed_home_team.casefold() == self.observed_away_team.casefold():
                    raise ValueError("observed home and away teams cannot be identical")
                if re.fullmatch(r"\d+\s*[-:]\s*\d+", self.observed_score.strip()) is None:
                    raise ValueError("observed_score must be a full-time score such as '2-1'")
        elif reviewed is not None or self.reviewer_id is not None:
            raise ValueError("review metadata is only allowed for verified evidence")

        if self.feature_snapshot_sha256 is not None:
            if not _SHA256.fullmatch(self.feature_snapshot_sha256):
                raise ValueError("feature_snapshot_sha256 must be a lowercase SHA-256 hex digest")
            if self.subject != "feature_snapshot":
                raise ValueError("feature_snapshot_sha256 is only valid for feature_snapshot evidence")
        if self.subject == "feature_snapshot" and self.feature_snapshot_sha256 is None:
            raise ValueError("feature_snapshot evidence requires feature_snapshot_sha256")

    def to_dict(self) -> dict[str, str | None]:
        """Serialize the complete evidence assertion with explicit UTC semantics."""
        timestamp_fields = (
            "retrieved_at_utc", "source_published_at_utc", "archive_capture_at_utc",
            "provider_processed_at_utc", "reviewed_at_utc",
        )
        result: dict[str, str | None] = {}
        for field in self.__dataclass_fields__:
            value = getattr(self, field)
            result[field] = value.isoformat() if field in timestamp_fields and value is not None else value
        return result

    @classmethod
    def from_dict(cls, payload: dict[str, object]) -> "AvailabilityEvidence":
        """Restore an evidence assertion from its explicit serialized fields."""
        if not isinstance(payload, dict):
            raise ValueError("evidence payload must be an object")
        allowed = set(cls.__dataclass_fields__)
        # Older serialized evidence had no sport_id. Keep it explicitly unscoped;
        # callers may use it for legacy v2 records, never to infer a v3 sport.
        if set(payload) == allowed - {"sport_id"}:
            payload = {**payload, "sport_id": None}
        if set(payload) != allowed:
            raise ValueError("evidence payload has missing or unexpected fields")
        values = dict(payload)
        for field in (
            "retrieved_at_utc", "source_published_at_utc", "archive_capture_at_utc",
            "provider_processed_at_utc", "reviewed_at_utc",
        ):
            value = values[field]
            if value is not None:
                if not isinstance(value, str):
                    raise ValueError(f"{field} must be an ISO-8601 string")
                try:
                    values[field] = datetime.fromisoformat(value)
                except ValueError as exc:
                    raise ValueError(f"{field} is not a valid ISO-8601 timestamp") from exc
        return cls(**values)

    @property
    def availability_bound_at_utc(self) -> datetime | None:
        """Return the timestamp supported by the evidence semantics, if any."""
        if self.evidence_class == "EXPLICIT_PUBLISHED_AT":
            return self.source_published_at_utc
        if self.evidence_class == "ARCHIVE_CAPTURE_UPPER_BOUND":
            return self.archive_capture_at_utc
        return None

    def is_usable_by(self, forecast_cutoff_utc: datetime) -> bool:
        """Whether reviewed evidence proves availability by a forecast cutoff.

        Provider processing timestamps and unknown evidence are deliberately
        never sufficient. A verified archive capture is usable only for
        cutoffs at or after the capture instant.
        """
        cutoff = _utc(forecast_cutoff_utc, "forecast_cutoff_utc", required=True)
        bound = self.availability_bound_at_utc
        return self.review_status == "verified" and bound is not None and bound <= cutoff
