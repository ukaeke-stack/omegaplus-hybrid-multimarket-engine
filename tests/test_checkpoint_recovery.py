from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.integrity_audit import (
    AuditEvent, AuditEventType, IntegrityAuditLedger,
)
from omegaplus_engine.data.signed_audit_checkpoint import create_signed_checkpoint
from omegaplus_engine.data.checkpoint_recovery import verify_checkpoint_recovery


def make_ledger():
    first = AuditEvent(
        "recovery-event-1", AuditEventType.SOURCE_RETRIEVED,
        datetime(2026, 12, 18, tzinfo=timezone.utc), source_id="provider-a",
    )
    second = AuditEvent(
        "recovery-event-2", AuditEventType.SOURCE_RETRIEVED,
        datetime(2026, 12, 18, 1, tzinfo=timezone.utc), source_id="provider-b",
    )
    return IntegrityAuditLedger().append(first).append(second)


def signer(payload):
    return b"recovery-test-signature:" + payload


def verifier(key_id, algorithm, payload, signature):
    return (
        key_id == "recovery-test-key"
        and algorithm == "test-only"
        and signature == signer(payload)
    )


def make_checkpoint(ledger, sequence, hour):
    prefix = IntegrityAuditLedger(ledger.entries[:sequence])
    return create_signed_checkpoint(
        prefix,
        ledger_id="recovery-ledger",
        key_id="recovery-test-key",
        algorithm="test-only",
        sign=signer,
        issued_at_utc=datetime(2026, 12, 18, hour, tzinfo=timezone.utc),
    )


def test_recovery_ready_when_archive_and_independent_head_anchor_match():
    ledger = make_ledger()
    earlier = make_checkpoint(ledger, 1, 2)
    latest = make_checkpoint(ledger, 2, 3)
    report = verify_checkpoint_recovery(
        (earlier, latest), latest, ledger,
        ledger_id="recovery-ledger", verify_signature=verifier,
    )
    assert report.ready is True
    assert report.ledger_sequence == 2
    assert report.archive_count == 2
    assert report.expected_sequence == 2
    assert report.issues == ()


def test_recovery_rejects_valid_but_stale_latest_checkpoint():
    ledger = make_ledger()
    stale = make_checkpoint(ledger, 1, 2)
    report = verify_checkpoint_recovery(
        (stale,), stale, ledger,
        ledger_id="recovery-ledger", verify_signature=verifier,
    )
    assert report.ready is False
    assert "expected_checkpoint_does_not_cover_ledger_head" in report.issues
    assert "expected_checkpoint_head_hash_mismatch" in report.issues


def test_recovery_rejects_archive_missing_independent_expected_checkpoint():
    ledger = make_ledger()
    earlier = make_checkpoint(ledger, 1, 2)
    latest = make_checkpoint(ledger, 2, 3)
    report = verify_checkpoint_recovery(
        (earlier,), latest, ledger,
        ledger_id="recovery-ledger", verify_signature=verifier,
    )
    assert report.ready is False
    assert "expected_checkpoint_missing_or_not_latest" in report.issues


def test_recovery_rejects_invalid_signature():
    ledger = make_ledger()
    valid = make_checkpoint(ledger, 2, 3)
    report = verify_checkpoint_recovery(
        (valid,), valid, ledger,
        ledger_id="recovery-ledger",
        verify_signature=lambda *_: False,
    )
    assert report.ready is False
    assert "expected_checkpoint_signature_or_anchor_invalid" in report.issues


def test_recovery_rejects_wrong_ledger_identity():
    ledger = make_ledger()
    latest = make_checkpoint(ledger, 2, 3)
    report = verify_checkpoint_recovery(
        (latest,), latest, ledger,
        ledger_id="different-ledger", verify_signature=verifier,
    )
    assert report.ready is False
    assert "checkpoint_signature_or_anchor_invalid" in report.issues
    assert "expected_checkpoint_signature_or_anchor_invalid" in report.issues


def test_recovery_requires_valid_input_contract():
    with pytest.raises(TypeError, match="IntegrityAuditLedger"):
        verify_checkpoint_recovery((), None, object(), ledger_id="ledger", verify_signature=verifier)
    with pytest.raises(ValueError, match="ledger_id"):
        verify_checkpoint_recovery((), None, IntegrityAuditLedger(), ledger_id=" ", verify_signature=verifier)
    with pytest.raises(TypeError, match="verify_signature"):
        verify_checkpoint_recovery((), None, IntegrityAuditLedger(), ledger_id="ledger", verify_signature=None)
