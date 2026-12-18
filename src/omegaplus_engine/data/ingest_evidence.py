"""Raw provider response capture and conservative timestamp chronology checks."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
import hashlib
from types import MappingProxyType
from typing import Mapping

from .provider_contract import TimestampSemantics


class QuarantineReason(str, Enum):
    EMPTY_RAW_RESPONSE = "empty_raw_response"
    INVALID_PROVIDER_TIMESTAMP = "invalid_provider_timestamp"
    PUBLICATION_AFTER_RETRIEVAL = "publication_after_retrieval"
    MISSING_REQUIRED_TIMESTAMP = "missing_required_timestamp"
    KICKOFF_AFTER_FINAL_OBSERVATION = "kickoff_after_final_observation"


@dataclass(frozen=True, slots=True)
class RawResponseEvidence:
    source_id: str
    request_correlation_id: str
    retrieved_at_utc: datetime
    raw_body: bytes
    body_sha256: str
    response_headers: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class ParsedProviderTimestamp:
    value: datetime | date
    precision: str


@dataclass(frozen=True, slots=True)
class ChronologyDecision:
    accepted: bool
    quarantine_reason: QuarantineReason | None = None


_ALLOWED_HEADERS = frozenset({
    "content-type", "etag", "date", "last-modified", "cache-control",
    "expires", "x-request-id", "x-provider-revision",
})


def _aware_utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def capture_raw_response(*, source_id: str, request_correlation_id: str,
                         retrieved_at_utc: datetime, raw_body: bytes,
                         response_headers: Mapping[str, str] | None = None) -> RawResponseEvidence:
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("source_id must be non-empty")
    if not isinstance(request_correlation_id, str) or not request_correlation_id.strip():
        raise ValueError("request_correlation_id must be non-empty")
    retrieved = _aware_utc(retrieved_at_utc, "retrieved_at_utc")
    if not isinstance(raw_body, bytes):
        raise ValueError("raw_body must be bytes")
    if not raw_body:
        raise ValueError(QuarantineReason.EMPTY_RAW_RESPONSE.value)
    safe: dict[str, str] = {}
    for name, value in (response_headers or {}).items():
        if not isinstance(name, str) or not isinstance(value, str):
            continue
        key = name.strip().lower()
        if key in _ALLOWED_HEADERS and "\r" not in value and "\n" not in value:
            safe[key] = value
    return RawResponseEvidence(
        source_id=source_id.strip(),
        request_correlation_id=request_correlation_id.strip(),
        retrieved_at_utc=retrieved,
        raw_body=raw_body,
        body_sha256=hashlib.sha256(raw_body).hexdigest(),
        response_headers=MappingProxyType(safe),
    )


def parse_provider_timestamp(value: str | int, semantics: TimestampSemantics) -> ParsedProviderTimestamp:
    if semantics is TimestampSemantics.DATE_ONLY:
        if not isinstance(value, str):
            raise ValueError("date-only timestamp must be an ISO date")
        try:
            parsed_date = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("invalid date-only timestamp") from exc
        if isinstance(value, str) and len(value) != 10:
            raise ValueError("date-only timestamp must use YYYY-MM-DD")
        return ParsedProviderTimestamp(parsed_date, "date")
    if semantics is TimestampSemantics.UNIX_EPOCH_SECONDS:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("epoch timestamp must be numeric seconds")
        try:
            parsed = datetime.fromtimestamp(value, timezone.utc)
        except (OverflowError, OSError, ValueError) as exc:
            raise ValueError("epoch timestamp is outside supported range") from exc
        return ParsedProviderTimestamp(parsed, "second")
    if semantics is TimestampSemantics.UTC_TIMESTAMP:
        if not isinstance(value, str):
            raise ValueError("UTC timestamp must be an ISO-8601 string")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("invalid provider timestamp") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("provider timestamp requires explicit timezone")
        precision = "fractional_second" if "." in value else "second"
        return ParsedProviderTimestamp(parsed.astimezone(timezone.utc), precision)
    raise ValueError("unsupported timestamp semantics")


def validate_event_chronology(*, retrieved_at_utc: datetime,
                              published_at: ParsedProviderTimestamp | None = None,
                              kickoff_at: ParsedProviderTimestamp | None = None,
                              final_observed_at_utc: datetime | None = None,
                              require_publication: bool = False) -> ChronologyDecision:
    retrieved = _aware_utc(retrieved_at_utc, "retrieved_at_utc")
    if published_at is None:
        if require_publication:
            return ChronologyDecision(False, QuarantineReason.MISSING_REQUIRED_TIMESTAMP)
    elif not isinstance(published_at.value, datetime):
        return ChronologyDecision(False, QuarantineReason.INVALID_PROVIDER_TIMESTAMP)
    elif _aware_utc(published_at.value, "published_at") > retrieved:
        return ChronologyDecision(False, QuarantineReason.PUBLICATION_AFTER_RETRIEVAL)
    if final_observed_at_utc is not None:
        final_observed = _aware_utc(final_observed_at_utc, "final_observed_at_utc")
        if kickoff_at is None or not isinstance(kickoff_at.value, datetime):
            return ChronologyDecision(False, QuarantineReason.INVALID_PROVIDER_TIMESTAMP)
        if _aware_utc(kickoff_at.value, "kickoff_at") > final_observed:
            return ChronologyDecision(False, QuarantineReason.KICKOFF_AFTER_FINAL_OBSERVATION)
    return ChronologyDecision(True)
