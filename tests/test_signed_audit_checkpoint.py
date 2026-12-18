from datetime import datetime, timezone

from omegaplus_engine.data.integrity_audit import (
    AuditEvent, AuditEventType, IntegrityAuditLedger,
)
from omegaplus_engine.data.signed_audit_checkpoint import (
    create_signed_checkpoint, verify_signed_checkpoint,
)


def make_ledger():
    event = AuditEvent(
        event_id="event-1",
        event_type=AuditEventType.SOURCE_RETRIEVED,
        occurred_at_utc=datetime(2026, 12, 18, tzinfo=timezone.utc),
        source_id="provider-a",
    )
    return IntegrityAuditLedger().append(event)


def test_checkpoint_signs_canonical_payload_and_verifies_prefix():
    ledger = make_ledger()
    signer = lambda payload: b"test-signature:" + payload[:8]
    checkpoint = create_signed_checkpoint(
        ledger, ledger_id="production-audit", key_id="kms:key-7",
        algorithm="test-only", sign=signer,
        issued_at_utc=datetime(2026, 12, 18, tzinfo=timezone.utc),
    )

    def verifier(key_id, algorithm, payload, signature):
        return (
            key_id == "kms:key-7" and algorithm == "test-only"
            and signature == signer(payload)
        )

    assert verify_signed_checkpoint(
        checkpoint, ledger, ledger_id="production-audit",
        verify_signature=verifier,
    )


def test_checkpoint_rejects_wrong_ledger_or_changed_prefix():
    ledger = make_ledger()
    signer = lambda payload: b"signature"
    checkpoint = create_signed_checkpoint(
        ledger, ledger_id="ledger-a", key_id="key-a",
        algorithm="test", sign=signer,
    )
    verifier = lambda key, algorithm, payload, signature: signature == b"signature"

    assert not verify_signed_checkpoint(
        checkpoint, ledger, ledger_id="ledger-b", verify_signature=verifier
    )
    changed = IntegrityAuditLedger()
    assert not verify_signed_checkpoint(
        checkpoint, changed, ledger_id="ledger-a", verify_signature=verifier
    )


def test_checkpoint_signature_covers_metadata():
    ledger = make_ledger()
    checkpoint = create_signed_checkpoint(
        ledger, ledger_id="ledger-a", key_id="key-a",
        algorithm="test", sign=lambda payload: payload,
    )
    verifier = lambda key, algorithm, payload, signature: payload == signature
    assert verify_signed_checkpoint(
        checkpoint, ledger, ledger_id="ledger-a", verify_signature=verifier
    )
    altered = type(checkpoint)(
        checkpoint.schema_version, checkpoint.ledger_id, checkpoint.sequence,
        checkpoint.head_hash, checkpoint.issued_at_utc, checkpoint.algorithm,
        "different-key", checkpoint.signature_b64,
    )
    assert not verify_signed_checkpoint(
        altered, ledger, ledger_id="ledger-a", verify_signature=verifier
    )
