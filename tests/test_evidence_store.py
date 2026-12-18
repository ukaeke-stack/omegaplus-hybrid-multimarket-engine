from __future__ import annotations

import base64
import hashlib
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.data.evidence_auth import (
    EvidenceEnvelope, EvidenceStatus, EvidenceVerifier, TrustedSigningKey,
    canonical_payload_bytes, signature_message,
)
from omegaplus_engine.data.evidence_store import SQLiteEvidenceStore

UTC = timezone.utc
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def key_material():
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return private, base64.b64encode(public).decode("ascii")


def trusted_key(public_b64, key_id="key-1", scopes=("payload-json-v1",)):
    return TrustedSigningKey(
        provider_id="provider-a", key_id=key_id, public_key_b64=public_b64,
        valid_from_utc=NOW - timedelta(days=1), valid_until_utc=NOW + timedelta(days=365),
        provenance="operator-approved synthetic test key",
        allowed_signature_scopes=scopes,
    )


def envelope(private, key_id="key-1", scope="payload-json-v1", evidence_id="ev-1"):
    payload = {"fixture_id": "fx-1", "market": "over_2_5"}
    unsigned = EvidenceEnvelope(
        evidence_id=evidence_id, provider_id="provider-a", payload=payload,
        payload_sha256=hashlib.sha256(canonical_payload_bytes(payload)).hexdigest(),
        key_id=key_id, signature_b64="placeholder", algorithm="Ed25519",
        retrieved_at_utc=NOW - timedelta(seconds=2),
        published_at_utc=NOW - timedelta(seconds=5), signature_scope=scope,
    )
    signature = base64.b64encode(private.sign(signature_message(unsigned))).decode("ascii")
    return EvidenceEnvelope(
        evidence_id=unsigned.evidence_id, provider_id=unsigned.provider_id,
        payload=unsigned.payload, payload_sha256=unsigned.payload_sha256,
        key_id=unsigned.key_id, signature_b64=signature, algorithm=unsigned.algorithm,
        retrieved_at_utc=unsigned.retrieved_at_utc, published_at_utc=unsigned.published_at_utc,
        signature_scope=scope,
    )


def test_registry_snapshot_roundtrip_and_rotation_history(tmp_path):
    private1, public1 = key_material()
    private2, public2 = key_material()
    store = SQLiteEvidenceStore(tmp_path / "evidence.sqlite")
    first = trusted_key(public1)
    store.save_trust_registry("registry-1", [first], created_at_utc=NOW)
    rotated = trusted_key(public2, key_id="key-2")
    store.save_trust_registry(
        "registry-2", [first, rotated], created_at_utc=NOW + timedelta(minutes=1),
        supersedes="registry-1",
    )
    assert store.load_trust_registry("registry-1") == (first,)
    assert store.load_trust_registry("registry-2") == (first, rotated)
    versions = store.list_trust_registry_versions()
    assert [item["version"] for item in versions] == ["registry-1", "registry-2"]
    assert versions[1]["supersedes"] == "registry-1"


def test_registry_versions_are_immutable(tmp_path):
    _, public = key_material()
    store = SQLiteEvidenceStore(tmp_path / "evidence.sqlite")
    store.save_trust_registry("registry-1", [trusted_key(public)], created_at_utc=NOW)
    with sqlite3.connect(store.database) as db:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("UPDATE trust_registry_versions SET version='changed' WHERE version='registry-1'")


def test_verifier_persists_audit_across_restart_and_hash_chain(tmp_path):
    private, public = key_material()
    store = SQLiteEvidenceStore(tmp_path / "evidence.sqlite")
    store.save_trust_registry("registry-1", [trusted_key(public)], created_at_utc=NOW)
    engine = EvidenceVerifier(
        store.load_trust_registry("registry-1"), audit_sink=store,
        trust_registry_version="registry-1",
    )
    result = engine.verify(envelope(private), now_utc=NOW)
    assert result.status is EvidenceStatus.CHRONOLOGY_VERIFIED
    assert store.verify_audit_chain() is True
    assert len(store.list_audit_events()) == 1
    reopened = SQLiteEvidenceStore(store.database)
    assert reopened.verify_audit_chain() is True
    assert reopened.list_audit_events()[0]["trust_registry_version"] == "registry-1"


def test_provider_bound_signature_scope_is_enforced(tmp_path):
    private, public = key_material()
    key = trusted_key(public, scopes=("provider-bound-json-v1",))
    signed = envelope(private, scope="provider-bound-json-v1")
    result = EvidenceVerifier([key]).verify(signed, now_utc=NOW)
    assert result.status is EvidenceStatus.CHRONOLOGY_VERIFIED

    payload_only = envelope(private, evidence_id="ev-2", scope="payload-json-v1")
    denied = EvidenceVerifier([key]).verify(payload_only, now_utc=NOW)
    assert denied.reason_code == "signature_scope_not_authorized"


def test_provider_bound_signature_cannot_be_replayed_for_another_provider():
    private, public = key_material()
    original = envelope(private, scope="provider-bound-json-v1")
    altered = EvidenceEnvelope(
        evidence_id="ev-altered", provider_id="provider-b", payload=original.payload,
        payload_sha256=original.payload_sha256, key_id=original.key_id,
        signature_b64=original.signature_b64, algorithm=original.algorithm,
        retrieved_at_utc=original.retrieved_at_utc,
        published_at_utc=original.published_at_utc,
        signature_scope="provider-bound-json-v1",
    )
    altered_provider = EvidenceEnvelope(
        evidence_id="ev-altered", provider_id=original.provider_id, payload=original.payload,
        payload_sha256=original.payload_sha256, key_id=original.key_id,
        signature_b64=original.signature_b64, algorithm=original.algorithm,
        retrieved_at_utc=original.retrieved_at_utc,
        published_at_utc=original.published_at_utc,
        schema_version="2", signature_scope="provider-bound-json-v1",
    )
    result = EvidenceVerifier([trusted_key(public, scopes=("provider-bound-json-v1",))]).verify(
        altered_provider, now_utc=NOW
    )
    assert result.reason_code == "invalid_signature"


def test_audit_rows_cannot_be_updated_or_deleted(tmp_path):
    private, public = key_material()
    store = SQLiteEvidenceStore(tmp_path / "evidence.sqlite")
    store.save_trust_registry("registry-1", [trusted_key(public)], created_at_utc=NOW)
    engine = EvidenceVerifier(
        store.load_trust_registry("registry-1"), audit_sink=store,
        trust_registry_version="registry-1",
    )
    engine.verify(envelope(private), now_utc=NOW)
    with sqlite3.connect(store.database) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM verification_audit")


def test_audit_hash_chain_detects_out_of_band_tampering(tmp_path):
    private, public = key_material()
    store = SQLiteEvidenceStore(tmp_path / "evidence.sqlite")
    store.save_trust_registry("registry-1", [trusted_key(public)], created_at_utc=NOW)
    engine = EvidenceVerifier(
        store.load_trust_registry("registry-1"), audit_sink=store,
        trust_registry_version="registry-1",
    )
    engine.verify(envelope(private), now_utc=NOW)
    assert store.verify_audit_chain() is True
    with sqlite3.connect(store.database) as db:
        db.execute("DROP TRIGGER audit_no_update")
        db.execute("UPDATE verification_audit SET reason_code='tampered' WHERE sequence=1")
    assert store.verify_audit_chain() is False


def test_registry_loader_detects_out_of_band_snapshot_tampering(tmp_path):
    _, public = key_material()
    store = SQLiteEvidenceStore(tmp_path / "evidence.sqlite")
    store.save_trust_registry("registry-1", [trusted_key(public)], created_at_utc=NOW)
    with sqlite3.connect(store.database) as db:
        db.execute("DROP TRIGGER trusted_keys_no_update")
        db.execute("UPDATE trusted_signing_keys SET provenance='altered' WHERE registry_version='registry-1'")
    with pytest.raises(ValueError, match="snapshot integrity"):
        store.load_trust_registry("registry-1")
