from datetime import date, datetime, timezone
import hashlib

import pytest

from omegaplus_engine.data.ingest_evidence import (
    QuarantineReason,
    capture_raw_response,
    parse_provider_timestamp,
    validate_event_chronology,
)
from omegaplus_engine.data.provider_contract import TimestampSemantics


NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def test_raw_capture_preserves_exact_bytes_digest_and_safe_headers():
    body = b'{"score": [2, 1]}\\n'
    evidence = capture_raw_response(
        source_id="demo",
        request_correlation_id="req-1",
        retrieved_at_utc=NOW,
        raw_body=body,
        response_headers={
            "Content-Type": "application/json",
            "ETag": '"abc"',
            "Authorization": "Bearer must-not-persist",
            "Set-Cookie": "session=secret",
        },
    )
    assert evidence.raw_body == body
    assert evidence.body_sha256 == hashlib.sha256(body).hexdigest()
    assert dict(evidence.response_headers) == {"content-type": "application/json", "etag": '"abc"'}
    assert "secret" not in repr(evidence)


def test_raw_capture_requires_timezone_aware_retrieval_and_nonempty_body():
    with pytest.raises(ValueError, match="timezone-aware"):
        capture_raw_response(source_id="demo", request_correlation_id="r", retrieved_at_utc=datetime(2026, 1, 1), raw_body=b"x")
    with pytest.raises(ValueError, match="empty_raw_response"):
        capture_raw_response(source_id="demo", request_correlation_id="r", retrieved_at_utc=NOW, raw_body=b"")


def test_parse_utc_timestamp_requires_explicit_timezone_and_preserves_precision():
    parsed = parse_provider_timestamp("2026-12-18T11:59:59.125+01:00", TimestampSemantics.UTC_TIMESTAMP)
    assert parsed.value == datetime(2026, 12, 18, 10, 59, 59, 125000, tzinfo=timezone.utc)
    assert parsed.precision == "fractional_second"
    with pytest.raises(ValueError, match="explicit timezone"):
        parse_provider_timestamp("2026-12-18T11:59:59", TimestampSemantics.UTC_TIMESTAMP)


def test_date_only_stays_date_and_cannot_prove_chronology():
    parsed = parse_provider_timestamp("2026-12-18", TimestampSemantics.DATE_ONLY)
    assert parsed.value == date(2026, 12, 18)
    decision = validate_event_chronology(retrieved_at_utc=NOW, published_at=parsed)
    assert decision.quarantine_reason is QuarantineReason.INVALID_PROVIDER_TIMESTAMP


def test_epoch_seconds_is_not_milliseconds():
    parsed = parse_provider_timestamp(1797591600, TimestampSemantics.UNIX_EPOCH_SECONDS)
    assert parsed.value == datetime.fromtimestamp(1797591600, timezone.utc)
    with pytest.raises(ValueError, match="numeric seconds"):
        parse_provider_timestamp("1797591600", TimestampSemantics.UNIX_EPOCH_SECONDS)


def test_publication_after_retrieval_is_quarantined_not_rewritten():
    published = parse_provider_timestamp("2026-12-18T12:00:01Z", TimestampSemantics.UTC_TIMESTAMP)
    decision = validate_event_chronology(retrieved_at_utc=NOW, published_at=published)
    assert not decision.accepted
    assert decision.quarantine_reason is QuarantineReason.PUBLICATION_AFTER_RETRIEVAL


def test_missing_publication_timestamp_is_not_imputed_when_required():
    decision = validate_event_chronology(retrieved_at_utc=NOW, require_publication=True)
    assert decision.quarantine_reason is QuarantineReason.MISSING_REQUIRED_TIMESTAMP


def test_kickoff_after_final_observation_is_quarantined():
    kickoff = parse_provider_timestamp("2026-12-18T12:01:00Z", TimestampSemantics.UTC_TIMESTAMP)
    decision = validate_event_chronology(
        retrieved_at_utc=NOW,
        kickoff_at=kickoff,
        final_observed_at_utc=NOW,
    )
    assert decision.quarantine_reason is QuarantineReason.KICKOFF_AFTER_FINAL_OBSERVATION



def test_malformed_header_keys_are_ignored_without_crashing():
    evidence = capture_raw_response(
        source_id="demo",
        request_correlation_id="r",
        retrieved_at_utc=NOW,
        raw_body=b"x",
        response_headers={None: "bad", "Content-Type": "application/json"},
    )
    assert dict(evidence.response_headers) == {"content-type": "application/json"}


def test_naive_provider_publication_and_final_observation_are_quarantined():
    naive_publication = parse_provider_timestamp("2026-12-18T11:00:00Z", TimestampSemantics.UTC_TIMESTAMP)
    object.__setattr__(naive_publication, "value", datetime(2026, 12, 18, 11, 0))
    publication_decision = validate_event_chronology(
        retrieved_at_utc=NOW,
        published_at=naive_publication,
    )
    assert publication_decision.quarantine_reason is QuarantineReason.INVALID_PROVIDER_TIMESTAMP

    kickoff = parse_provider_timestamp("2026-12-18T10:00:00Z", TimestampSemantics.UTC_TIMESTAMP)
    observation_decision = validate_event_chronology(
        retrieved_at_utc=NOW,
        kickoff_at=kickoff,
        final_observed_at_utc=datetime(2026, 12, 18, 11, 0),
    )
    assert observation_decision.quarantine_reason is QuarantineReason.INVALID_PROVIDER_TIMESTAMP
