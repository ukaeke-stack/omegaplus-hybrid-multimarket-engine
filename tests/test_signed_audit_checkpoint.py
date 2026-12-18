from datetime import datetime, timezone

from omegaplus_engine.data.integrity_audit import (
    AuditEvent, AuditEventType, IntegrityAuditLedger,
)
from omegaplus_engine.data.signed_audit_checkpoint import (
    create_signed_checkpoint, verify_signed_checkpoint, verify_checkpoint_series,
)


def make_ledger():
    first = AuditEvent("event-1", AuditEventType.SOURCE_RETRIEVED,
                       datetime(2026, 12, 18, tzinfo=timezone.utc), source_id="provider-a")
    second = AuditEvent("event-2", AuditEventType.SOURCE_RETRIEVED,
                        datetime(2026, 12, 18, 1, tzinfo=timezone.utc), source_id="provider-b")
    return IntegrityAuditLedger().append(first).append(second)


def signer(payload):
    return b"test-signature:" + payload


def verifier(key_id, algorithm, payload, signature):
    return key_id == "kms:key-7" and algorithm == "test-only" and signature == signer(payload)


def checkpoint(ledger, sequence, issued):
    prefix = IntegrityAuditLedger(ledger.entries[:sequence])
    return create_signed_checkpoint(
        prefix, ledger_id="production-audit", key_id="kms:key-7",
        algorithm="test-only", sign=signer, issued_at_utc=issued,
    )


def test_checkpoint_signs_canonical_payload_and_verifies_prefix():
    ledger = make_ledger()
    item = checkpoint(ledger, 1, datetime(2026, 12, 18, 2, tzinfo=timezone.utc))
    assert verify_signed_checkpoint(item, ledger, ledger_id="production-audit", verify_signature=verifier)


def test_checkpoint_rejects_wrong_ledger_or_changed_prefix():
    ledger = make_ledger()
    item = checkpoint(ledger, 1, datetime(2026, 12, 18, 2, tzinfo=timezone.utc))
    assert not verify_signed_checkpoint(item, ledger, ledger_id="ledger-b", verify_signature=verifier)
    assert not verify_signed_checkpoint(item, IntegrityAuditLedger(), ledger_id="production-audit",
                                        verify_signature=verifier)


def test_checkpoint_signature_covers_metadata():
    ledger = make_ledger()
    item = checkpoint(ledger, 1, datetime(2026, 12, 18, 2, tzinfo=timezone.utc))
    altered = type(item)(item.schema_version, item.ledger_id, item.sequence, item.head_hash,
                         item.issued_at_utc, item.algorithm, "different-key", item.signature_b64)
    assert not verify_signed_checkpoint(altered, ledger, ledger_id="production-audit",
                                        verify_signature=verifier)


def test_checkpoint_series_accepts_monotonic_prefix_anchors():
    ledger = make_ledger()
    items = (
        checkpoint(ledger, 1, datetime(2026, 12, 18, 2, tzinfo=timezone.utc)),
        checkpoint(ledger, 2, datetime(2026, 12, 18, 3, tzinfo=timezone.utc)),
    )
    report = verify_checkpoint_series(items, ledger, ledger_id="production-audit",
                                       verify_signature=verifier)
    assert report.valid is True
    assert report.checkpoint_count == 2


def test_checkpoint_series_rejects_rollback_and_duplicate_sequence():
    ledger = make_ledger()
    first = checkpoint(ledger, 2, datetime(2026, 12, 18, 3, tzinfo=timezone.utc))
    earlier = checkpoint(ledger, 1, datetime(2026, 12, 18, 4, tzinfo=timezone.utc))
    report = verify_checkpoint_series((first, earlier), ledger, ledger_id="production-audit",
                                      verify_signature=verifier)
    assert report.valid is False
    assert "checkpoint_sequence_not_increasing" in report.issues


def test_checkpoint_series_rejects_timestamp_regression():
    ledger = make_ledger()
    items = (
        checkpoint(ledger, 1, datetime(2026, 12, 18, 4, tzinfo=timezone.utc)),
        checkpoint(ledger, 2, datetime(2026, 12, 18, 3, tzinfo=timezone.utc)),
    )
    report = verify_checkpoint_series(items, ledger, ledger_id="production-audit",
                                       verify_signature=verifier)
    assert report.valid is False
    assert "checkpoint_timestamp_regressed" in report.issues


def test_checkpoint_json_round_trip_preserves_signature_and_verifies():
    ledger = make_ledger()
    item = checkpoint(ledger, 2, datetime(2026, 12, 18, 5, tzinfo=timezone.utc))
    restored = type(item).from_json(item.to_json())
    assert restored == item
    assert verify_signed_checkpoint(restored, ledger, ledger_id="production-audit",
                                    verify_signature=verifier)


def test_checkpoint_json_rejects_unknown_or_missing_fields():
    import json
    ledger = make_ledger()
    item = checkpoint(ledger, 1, datetime(2026, 12, 18, 2, tzinfo=timezone.utc))
    payload = item.to_dict()
    payload["unexpected"] = "value"
    try:
        type(item).from_json(json.dumps(payload))
    except ValueError as exc:
        assert "fields" in str(exc)
    else:
        raise AssertionError("unknown field was accepted")


def test_checkpoint_json_rejects_duplicate_fields():
    ledger = make_ledger()
    item = checkpoint(ledger, 1, datetime(2026, 12, 18, 2, tzinfo=timezone.utc))
    serialized = item.to_json()
    duplicate = serialized[:-1] + ',"sequence":1}'
    try:
        type(item).from_json(duplicate)
    except ValueError as exc:
        assert "duplicate" in str(exc)
    else:
        raise AssertionError("duplicate field was accepted")


def test_checkpoint_rejects_boolean_schema_version_and_malformed_timestamp():
    import pytest
    ledger = make_ledger()
    item = checkpoint(ledger, 1, datetime(2026, 12, 18, 2, tzinfo=timezone.utc))
    with pytest.raises(ValueError, match="schema_version"):
        type(item)(True, item.ledger_id, item.sequence, item.head_hash, item.issued_at_utc,
                   item.algorithm, item.key_id, item.signature_b64)
    with pytest.raises(ValueError, match="ISO-8601"):
        type(item)(1, item.ledger_id, item.sequence, item.head_hash, "not-a-time",
                   item.algorithm, item.key_id, item.signature_b64)


def test_checkpoint_creator_rejects_non_datetime_issue_time():
    import pytest
    ledger = make_ledger()
    with pytest.raises(TypeError, match="datetime"):
        create_signed_checkpoint(ledger, ledger_id="production-audit", key_id="kms:key-7",
                                 algorithm="test-only", sign=signer, issued_at_utc="2026-12-18T00:00:00Z")


def test_expected_checkpoint_requires_independently_supplied_latest_anchor():
    ledger = make_ledger()
    first = checkpoint(ledger, 1, datetime(2026, 12, 18, 2, tzinfo=timezone.utc))
    latest = checkpoint(ledger, 2, datetime(2026, 12, 18, 3, tzinfo=timezone.utc))
    from omegaplus_engine.data.signed_audit_checkpoint import verify_expected_checkpoint
    report = verify_expected_checkpoint(
        (first, latest), latest, ledger, ledger_id="production-audit",
        verify_signature=verifier,
    )
    assert report.valid is True
    assert report.observed_latest_sequence == 2


def test_expected_checkpoint_detects_omitted_newest_archive():
    ledger = make_ledger()
    retained_latest = checkpoint(ledger, 2, datetime(2026, 12, 18, 3, tzinfo=timezone.utc))
    stale = checkpoint(ledger, 1, datetime(2026, 12, 18, 2, tzinfo=timezone.utc))
    from omegaplus_engine.data.signed_audit_checkpoint import verify_expected_checkpoint
    report = verify_expected_checkpoint(
        (stale,), retained_latest, ledger, ledger_id="production-audit",
        verify_signature=verifier,
    )
    assert report.valid is False
    assert "expected_checkpoint_missing_or_not_latest" in report.issues


def test_expected_checkpoint_rejects_empty_archive_history():
    ledger = make_ledger()
    latest = checkpoint(ledger, 2, datetime(2026, 12, 18, 3, tzinfo=timezone.utc))
    from omegaplus_engine.data.signed_audit_checkpoint import verify_expected_checkpoint
    report = verify_expected_checkpoint(
        (), latest, ledger, ledger_id="production-audit",
        verify_signature=verifier,
    )
    assert report.valid is False
    assert "checkpoint_history_empty" in report.issues
