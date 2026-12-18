"""Immutable raw-response capture and conservative timestamp chronology checks.

This module preserves source evidence; it never invents publication timestamps or
repairs malformed provider time values.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
import hashlib
from typing import Mapping

from .provider_contract import TimestampSemantics


class QuarantineReason(str, Enum):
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
    response_headers: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class ParsedProviderTimestamp:
    value: datetime | date
    precision: str


@dataclass(frozen=True, slots=True)
class ChronologyDecision:
    accepted: bool
    quarantine_reason: QuarantineReason | None = None


_SAFE_RESPONSE_HEADERS = frozenset({
    "content-type", "content-length", "etag", "last-modified", "date",
    "cache-control", "expires", "age", "vary", "x-request-id",
})


def _aware_utc(value: datetime, field: str) -> datetime:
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
    """Capture exact response bytes and a conservative allowlist of safe headers."""
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("source_id must be non-empty")
    if not isinstance(request_correlation_id, str) or not request_correlation_id.strip():
        raise ValueError("request_correlation_id must be non-empty")
    retrieved = _aware_utc(retrieved_at_utc, "retrieved_at_utc")
    if not isinstance(raw_body, bytes) or not raw_body:
        raise ValueError("empty_raw_response")
    safe: list[tuple[str, str]] = []
    for key, value in (response_headers or {}).items():
        normalized = str(key).strip().lower()
        if normalized in _SAFE_RESPONSE_HEADERS:
            safe.append((normalized, str(value)))
    safe.sort()
    return RawResponseEvidence(
        source_id=source_id,
        request_correlation_id=request_correlation_id,
        retrieved_at_utc=retrieved,
        raw_body=raw_body,
        body_sha256=hashlib.sha256(raw_body).hexdigest(),
        response_headers=tuple(safe),
    )


def parse_provider_timestamp(
    raw: str | int,
    semantics: TimestampSemantics,
) -> ParsedProviderTimestamp:
    """Parse according to the declared source contract, rejecting ambiguous values."""
    if semantics is TimestampSemantics.UTC_TIMESTAMP:
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError("UTC timestamp must be a non-empty string")
        try:
            parsed = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("invalid provider timestamp") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("UTC timestamp requires explicit timezone")
        precision = "fractional_second" if "." in raw else (
            "second" if "T" in raw or " " in raw else "unknown"
        )
        return ParsedProviderTimestamp(parsed.astimezone(timezone.utc), precision)

    if semantics is TimestampSemantics.DATE_ONLY:
        if not isinstance(raw, str):
            raise ValueError("date-only timestamp must be an ISO date string")
        try:
            parsed_date = date.fromisoformat(raw)
        except ValueError as exc:
            raise ValueError("invalid date-only timestamp") from exc
        if len(raw) != 10:
            raise ValueError("date-only timestamp must use YYYY-MM-DD")
        return ParsedProviderTimestamp(parsed_date, "date")

    if semantics is TimestampSemantics.UNIX_EPOCH_SECONDS:
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise ValueError("UNIX epoch requires numeric seconds as an integer")
        try:
            parsed_epoch = datetime.fromtimestamp(raw, tz=timezone.utc)
        except (OverflowError, OSError, ValueError) as exc:
            raise ValueError("invalid UNIX epoch seconds") from exc
        return ParsedProviderTimestamp(parsed_epoch, "second")

    raise ValueError("unsupported provider timestamp semantics")


def validate_event_chronology(
    *,
    retrieved_at_utc: datetime,
    published_at: ParsedProviderTimestamp | None = None,
    kickoff_at: ParsedProviderTimestamp | None = None,
    final_observed_at_utc: datetime | None = None,
    require_publication: bool = False,
) -> ChronologyDecision:
    """Fail closed when available evidence cannot establish valid event chronology."""
    try:
        retrieved = _aware_utc(retrieved_at_utc, "retrieved_at_utc")
        final_observed = (
            _aware_utc(final_observed_at_utc, "final_observed_at_utc")
            if final_observed_at_utc is not None else None
        )
    except ValueError:
        return ChronologyDecision(False, QuarantineReason.INVALID_PROVIDER_TIMESTAMP)

    if require_publication and published_at is None:
        return ChronologyDecision(False, QuarantineReason.MISSING_REQUIRED_TIMESTAMP)

    for item in (published_at, kickoff_at):
        if item is not None and not isinstance(item.value, datetime):
            return ChronologyDecision(False, QuarantineReason.INVALID_PROVIDER_TIMESTAMP)
        if item is not None:
            try:
                _aware_utc(item.value, "provider_timestamp")
            except ValueError:
                return ChronologyDecision(False, QuarantineReason.INVALID_PROVIDER_TIMESTAMP)

    if published_at is not None:
        published = _aware_utc(published_at.value, "published_at")
        if published > retrieved:
            return ChronologyDecision(False, QuarantineReason.PUBLICATION_AFTER_RETRIEVAL)

    if kickoff_at is not None and final_observed is not None:
        kickoff = _aware_utc(kickoff_at.value, "kickoff_at")
        if kickoff > final_observed:
            return ChronologyDecision(False, QuarantineReason.KICKOFF_AFTER_FINAL_OBSERVATION)

    return ChronologyDecision(True, None)
