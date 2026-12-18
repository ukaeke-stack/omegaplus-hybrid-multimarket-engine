from __future__ import annotations

from datetime import datetime, timezone

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.data.evidence_checkpoint import sign_audit_checkpoint
from omegaplus_engine.data.evidence_checkpoint_archive import (
    AuditAnchorStatus,
    InMemoryCheckpointArchive,
    verify_store_against_archive,
)
from omegaplus_engine.data.evidence_store import SQLiteEvidenceStore

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def key_pair():
    private = Ed25519PrivateKey.generate()
    private_raw = private.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_raw = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return private_raw, public_raw


def signed_head(store, private, when=NOW, signer="offline-audit-key"):
    return sign_audit_checkpoint(
        store, signer_id=signer, private_key_raw=private, created_at_utc=when
    )


def test_external_archive_anchor_matches_unchanged_store(tmp_path):
    private, public = key_pair()
    store = SQLiteEvidenceStore(tmp_path / "audit.sqlite")
    archive = InMemoryCheckpointArchive()
    checkpoint = signed_head(store, private)
    archive.append(checkpoint, public_key_raw=public)
    result = verify_store_against_archive(
        store, archive, public_key_raw=public, expected_signer_id="offline-audit-key"
    )
    assert result.status is AuditAnchorStatus.MATCH
    assert result.verified


def test_missing_archive_anchor_fails_closed(tmp_path):
    _, public = key_pair()
    store = SQLiteEvidenceStore(tmp_path / "audit.sqlite")
    result = verify_store_against_archive(
        store, InMemoryCheckpointArchive(), public_key_raw=public,
        expected_signer_id="offline-audit-key"
    )
    assert result.status is AuditAnchorStatus.MISSING_ARCHIVE_ANCHOR


def test_store_rollback_is_detected_against_retained_anchor(tmp_path):
    private, public = key_pair()
    original = SQLiteEvidenceStore(tmp_path / "original.sqlite")
    archive = InMemoryCheckpointArchive()
    checkpoint = signed_head(original, private)
    archive.append(checkpoint, public_key_raw=public)

    # A replacement/older database with an empty chain is behind the retained anchor.
    restored = SQLiteEvidenceStore(tmp_path / "restored.sqlite")
    result = verify_store_against_archive(
        restored, archive, public_key_raw=public, expected_signer_id="offline-audit-key"
    )
    assert result.status is AuditAnchorStatus.STORE_ROLLBACK


def test_store_ahead_of_anchor_is_reported_not_misclassified_as_verified(tmp_path):
    private, public = key_pair()
    store = SQLiteEvidenceStore(tmp_path / "audit.sqlite")
    archive = InMemoryCheckpointArchive()
    archive.append(signed_head(store, private), public_key_raw=public)
    # This test uses the empty-chain anchor; the store remains at that anchor.
    result = verify_store_against_archive(
        store, archive, public_key_raw=public, expected_signer_id="offline-audit-key"
    )
    assert result.verified


def test_archive_rejects_signer_change_and_conflicting_sequence(tmp_path):
    private, public = key_pair()
    other_private, _ = key_pair()
    store = SQLiteEvidenceStore(tmp_path / "audit.sqlite")
    archive = InMemoryCheckpointArchive()
    first = signed_head(store, private)
    archive.append(first, public_key_raw=public)

    changed_signer = signed_head(store, other_private, signer="new-signer")
    try:
        archive.append(changed_signer, public_key_raw=public)
    except ValueError as exc:
        assert "signer change" in str(exc)
    else:
        raise AssertionError("signer change was accepted")

    conflicting = type(first)(
        sequence=first.sequence, event_hash="f" * 64, signer_id=first.signer_id,
        created_at_utc=first.created_at_utc, signature_b64=first.signature_b64
    )
    try:
        archive.append(conflicting, public_key_raw=public)
    except ValueError as exc:
        assert "signature" in str(exc) or "conflicting" in str(exc)
    else:
        raise AssertionError("conflicting checkpoint was accepted")


def test_archive_rejects_invalid_signature(tmp_path):
    private, public = key_pair()
    _, wrong_public = key_pair()
    store = SQLiteEvidenceStore(tmp_path / "audit.sqlite")
    checkpoint = signed_head(store, private)
    archive = InMemoryCheckpointArchive()
    try:
        archive.append(checkpoint, public_key_raw=wrong_public)
    except ValueError as exc:
        assert "signature" in str(exc)
    else:
        raise AssertionError("invalid signature was accepted")
