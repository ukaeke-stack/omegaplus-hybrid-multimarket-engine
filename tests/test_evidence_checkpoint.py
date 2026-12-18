from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.data.evidence_checkpoint import (
    sign_audit_checkpoint, verify_audit_checkpoint,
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


def test_signed_checkpoint_anchors_empty_chain_and_verifies(tmp_path):
    private, public = key_pair()
    store = SQLiteEvidenceStore(tmp_path / "audit.sqlite")
    checkpoint = sign_audit_checkpoint(
        store, signer_id="offline-audit-key", private_key_raw=private,
        created_at_utc=NOW,
    )
    assert checkpoint.sequence == 0
    assert checkpoint.event_hash == "GENESIS"
    assert verify_audit_checkpoint(checkpoint, public_key_raw=public)


def test_checkpoint_rejects_tampering_and_wrong_signer_key(tmp_path):
    private, public = key_pair()
    _, other_public = key_pair()
    store = SQLiteEvidenceStore(tmp_path / "audit.sqlite")
    checkpoint = sign_audit_checkpoint(
        store, signer_id="offline-audit-key", private_key_raw=private,
        created_at_utc=NOW,
    )
    assert not verify_audit_checkpoint(replace(checkpoint, signer_id="attacker"), public_key_raw=public)
    assert not verify_audit_checkpoint(checkpoint, public_key_raw=other_public)


def test_checkpoint_progression_is_monotonic_and_same_head_is_idempotent(tmp_path):
    private, public = key_pair()
    store = SQLiteEvidenceStore(tmp_path / "audit.sqlite")
    first = sign_audit_checkpoint(
        store, signer_id="offline-audit-key", private_key_raw=private,
        created_at_utc=NOW,
    )
    same = sign_audit_checkpoint(
        store, signer_id="offline-audit-key", private_key_raw=private,
        created_at_utc=NOW + timedelta(seconds=1),
    )
    assert verify_audit_checkpoint(same, public_key_raw=public, previous_checkpoint=first)
    assert not verify_audit_checkpoint(first, public_key_raw=public, minimum_sequence=1)


def test_checkpoint_refuses_invalid_audit_chain(tmp_path):
    private, _ = key_pair()
    store = SQLiteEvidenceStore(tmp_path / "audit.sqlite")
    store.save_trust_registry("registry-1", [], created_at_utc=NOW)
    with store._connect() as db:
        db.execute(
            "INSERT INTO verification_audit(evidence_id,provider_id,payload_sha256,key_id,"
            "policy_version,verifier_version,trust_registry_version,decided_at_utc,status,"
            "reason_code,previous_hash,event_hash) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            ("e","p","0"*64,"k","p1","v1","registry-1","2026-12-18T12:00:00+00:00",
             "rejected","tampered","GENESIS","bad-hash"),
        )
    with pytest.raises(ValueError, match="invalid audit chain"):
        sign_audit_checkpoint(
            store, signer_id="offline-audit-key", private_key_raw=private,
            created_at_utc=NOW,
        )


def test_checkpoint_rejects_naive_creation_time(tmp_path):
    private, _ = key_pair()
    store = SQLiteEvidenceStore(tmp_path / "audit.sqlite")
    with pytest.raises(ValueError, match="timezone-aware"):
        sign_audit_checkpoint(
            store, signer_id="offline-audit-key", private_key_raw=private,
            created_at_utc=datetime(2026, 12, 18, 12, 0),
        )
