"""Provider-neutral raw response capture and timestamp chronology gates.

This boundary is transport-agnostic: callers supply response bytes and metadata.
It never performs network I/O, infers publication times, or persists credentials.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
import hashlib
import math
from typing import Mapping
from uuid import uuid4

from omegaplus_engine.data.provider_contract import TimestampSemantics


class QuarantineReason(str, Enum):
    INVALID_RETRIEVAL_TIME = "invalid_retrieval_time"
    INVALID_PROVIDER_TIMESTAMP = "invalid_provider_timestamp"
    MISSING_REQUIRED_TIMESTAMP = "missing_required_timestamp"
    PUBLICATION_AFTER_RETRIEVAL = "publication_after_retrieval"
    KICKOFF_AFTER_FINAL_OBSERVATION = "kickoff_after_final_observation"
    EMPTY_RAW_RESPONSE = "empty_raw_response"


@dataclass(frozen=True, slots=True)
class ParsedProviderTimestamp:
    value: datetime | date
    semantics: TimestampSemantics
    precision: str


@dataclass(frozen=True, slots=True)
class RawResponseEvidence:
    evidence_id: str
    source_id: str
    request_correlation_id: str
    retrieved_at_utc: datetime
    raw_body: bytes
    body_sha256: str
    response_headers: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class ChronologyDecision:
    accepted: bool
    quarantine_reason: QuarantineReason | None = None


_ALLOWED_HEADERS = frozenset({
    "content-type", "content-length", "etag", "last-modified",
    "date", "x-request-id", "retry-after",
})


def _as_utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def capture_raw_response(
    *,
    source_id: str,
    request_correlation_id: str,
    retrieved_at_utc: datetime,
    raw_body: bytes,
    response_headers: Mapping[str, str] | None = None,
) -> RawResponseEvidence:
    """Capture exact bytes and a digest; retain only explicitly safe headers."""
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("source_id must be non-empty")
    if not isinstance(request_correlation_id, str) or not request_correlation_id.strip():
        raise ValueError("request_correlation_id must be non-empty")
    retrieved = _as_utc(retrieved_at_utc, "retrieved_at_utc")
    if not isinstance(raw_body, bytes):
        raise TypeError("raw_body must be bytes")
    if not raw_body:
        raise ValueError(QuarantineReason.EMPTY_RAW_RESPONSE.value)
    safe_headers = []
    for name, value in (response_headers or {}).items():
        if not isinstance(name, str) or not isinstance(value, str):
            continue
        normalized = name.strip().lower()
        if normalized in _ALLOWED_HEADERS:
            safe_headers.append((normalized, value[:512]))
    return RawResponseEvidence(
        evidence_id=str(uuid4()),
        source_id=source_id.strip(),
        request_correlation_id=request_correlation_id.strip(),
        retrieved_at_utc=retrieved,
        raw_body=raw_body,
        body_sha256=hashlib.sha256(raw_body).hexdigest(),
        response_headers=tuple(sorted(safe_headers)),
    )


def parse_provider_timestamp(value: object, semantics: TimestampSemantics) -> ParsedProviderTimestamp:
    """Parse only the declared representation; never invent missing precision."""
    if semantics is TimestampSemantics.DATE_ONLY:
        if not isinstance(value, str):
            raise ValueError("date-only timestamp must be an ISO date string")
        try:
            parsed_date = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("invalid date-only timestamp") from exc
        if parsed_date.isoformat() != value:
            raise ValueError("date-only timestamp must use YYYY-MM-DD")
        return ParsedProviderTimestamp(parsed_date, semantics, "day")

    if semantics is TimestampSemantics.UNIX_EPOCH_SECONDS:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Unix epoch timestamp must be numeric seconds")
        if not math.isfinite(value):
            raise ValueError("Unix epoch timestamp must be finite")
        try:
            parsed = datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, OSError, ValueError) as exc:
            raise ValueError("Unix epoch timestamp is out of range") from exc
        return ParsedProviderTimestamp(parsed, semantics, "second" if float(value).is_integer() else "fractional_second")

    if semantics is TimestampSemantics.UTC_TIMESTAMP:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("UTC timestamp must be an ISO-8601 string")
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("invalid UTC timestamp") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("UTC timestamp must include an explicit timezone")
        precision = "fractional_second" if parsed.microsecond else "second"
        return ParsedProviderTimestamp(parsed.astimezone(timezone.utc), semantics, precision)
    raise ValueError("unsupported timestamp semantics")


def validate_event_chronology(
    *,
    retrieved_at_utc: datetime,
    published_at: ParsedProviderTimestamp | None = None,
    kickoff_at: ParsedProviderTimestamp | None = None,
    final_observed_at_utc: datetime | None = None,
    require_publication: bool = False,
) -> ChronologyDecision:
    """Check only declared timestamps; date-only values cannot prove event order."""
    try:
        retrieved = _as_utc(retrieved_at_utc, "retrieved_at_utc")
    except ValueError:
        return ChronologyDecision(False, QuarantineReason.INVALID_RETRIEVAL_TIME)

    if require_publication and published_at is None:
        return ChronologyDecision(False, QuarantineReason.MISSING_REQUIRED_TIMESTAMP)
    if published_at is not None:
        if not isinstance(published_at.value, datetime):
            return ChronologyDecision(False, QuarantineReason.INVALID_PROVIDER_TIMESTAMP)
        try:
            published = _as_utc(published_at.value, "published_at")
        except ValueError:
            return ChronologyDecision(False, QuarantineReason.INVALID_PROVIDER_TIMESTAMP)
        if published > retrieved:
            return ChronologyDecision(False, QuarantineReason.PUBLICATION_AFTER_RETRIEVAL)

    if final_observed_at_utc is not None and kickoff_at is not None:
        if not isinstance(kickoff_at.value, datetime):
            return ChronologyDecision(False, QuarantineReason.INVALID_PROVIDER_TIMESTAMP)
        try:
            observed = _as_utc(final_observed_at_utc, "final_observed_at_utc")
            kickoff = _as_utc(kickoff_at.value, "kickoff_at")
        except ValueError:
            return ChronologyDecision(False, QuarantineReason.INVALID_PROVIDER_TIMESTAMP)
        if kickoff > observed:
            return ChronologyDecision(False, QuarantineReason.KICKOFF_AFTER_FINAL_OBSERVATION)

    return ChronologyDecision(True)
