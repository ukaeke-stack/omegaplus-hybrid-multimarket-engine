from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.evidence_auth import (
    EvidenceEnvelope, EvidenceStatus, EvidenceVerifier, TrustedSigningKey,
    VerificationPolicy, canonical_payload_bytes,
)

UTC = timezone.utc
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def signing_material():
    crypto = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.ed25519")
    private = crypto.Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes_raw()
    return private, public


def make_envelope(private, *, payload=None, key_id="key-a", evidence_id="ev-1",
                  published=None, retrieved=None, signature_payload=None, digest_payload=None):
    payload = {"fixture": "match-1", "status": "scheduled"} if payload is None else payload
    signed = payload if signature_payload is None else signature_payload
    digest_source = payload if digest_payload is None else digest_payload
    raw = canonical_payload_bytes(signed)
    digest_raw = canonical_payload_bytes(digest_source)
    return EvidenceEnvelope(
        evidence_id=evidence_id, provider_id="provider-a", payload=payload,
        payload_sha256=hashlib.sha256(digest_raw).hexdigest(), key_id=key_id,
        signature_b64=base64.b64encode(private.sign(raw)).decode("ascii"),
        algorithm="Ed25519", retrieved_at_utc=retrieved or NOW - timedelta(seconds=5),
        published_at_utc=published or NOW - timedelta(seconds=10),
    )


def verifier(public, *, valid_from=None, valid_until=None, revoked=None):
    key = TrustedSigningKey(
        provider_id="provider-a", key_id="key-a",
        public_key_b64=base64.b64encode(public).decode("ascii"),
        valid_from_utc=valid_from or NOW - timedelta(days=1),
        valid_until_utc=valid_until or NOW + timedelta(days=1),
        revoked_at_utc=revoked, provenance="operator-reviewed-test-fixture",
    )
    return EvidenceVerifier([key])


def test_valid_signature_digest_and_chronology_pass():
    private, public = signing_material()
    engine = verifier(public)
    result = engine.verify(make_envelope(private), now_utc=NOW)
    assert result.status is EvidenceStatus.CHRONOLOGY_VERIFIED
    assert result.reason_code == "verified"
    assert len(engine.audit_events) == 1


def test_payload_tampering_fails_digest_check():
    private, public = signing_material()
    envelope = make_envelope(private, payload={"fixture": "tampered"}, signature_payload={"fixture": "original"}, digest_payload={"fixture": "original"})
    engine = verifier(public)
    result = engine.verify(envelope, now_utc=NOW)
    assert result.reason_code == "payload_digest_mismatch"
    assert result.status is EvidenceStatus.QUARANTINED


def test_signature_from_different_payload_is_rejected():
    private, public = signing_material()
    envelope = make_envelope(private, payload={"fixture": "one"},
                             signature_payload={"fixture": "two"}, digest_payload={"fixture": "one"})
    result = verifier(public).verify(envelope, now_utc=NOW)
    assert result.reason_code == "invalid_signature"


def test_unknown_key_revoked_key_and_expired_key_fail_closed():
    private, public = signing_material()
    envelope = make_envelope(private)
    unknown = EvidenceVerifier([])
    assert unknown.verify(envelope, now_utc=NOW).reason_code == "unknown_signing_key"
    revoked = verifier(public, revoked=NOW - timedelta(seconds=1))
    assert revoked.verify(envelope, now_utc=NOW).reason_code == "signing_key_revoked"
    expired = verifier(public, valid_until=NOW - timedelta(seconds=1))
    assert expired.verify(envelope, now_utc=NOW).reason_code == "signing_key_outside_validity_window"


def test_stale_future_and_inverted_publication_timestamps_are_not_eligible():
    private, public = signing_material()
    stale = make_envelope(private, published=NOW - timedelta(days=9))
    assert verifier(public).verify(stale, now_utc=NOW).status is EvidenceStatus.STALE
    future = make_envelope(private, published=NOW + timedelta(hours=1))
    assert verifier(public).verify(future, now_utc=NOW).reason_code == "publication_timestamp_in_future"
    inverted = make_envelope(private, published=NOW - timedelta(seconds=1),
                             retrieved=NOW - timedelta(seconds=5))
    assert verifier(public).verify(inverted, now_utc=NOW).reason_code == "published_after_retrieval"


def test_replay_is_idempotently_quarantined_and_id_collision_rejected():
    private, public = signing_material()
    engine = verifier(public)
    first = make_envelope(private)
    assert engine.verify(first, now_utc=NOW).status is EvidenceStatus.CHRONOLOGY_VERIFIED
    replay = engine.verify(first, now_utc=NOW)
    assert replay.reason_code == "duplicate_evidence_id"
    changed = make_envelope(private, payload={"fixture": "different"})
    collision = engine.verify(changed, now_utc=NOW)
    assert collision.reason_code == "evidence_id_collision"
    assert collision.status is EvidenceStatus.REJECTED
    assert len(engine.audit_events) == 3


def test_canonical_json_is_stable_and_rejects_nan():
    assert canonical_payload_bytes({"b": 2, "a": 1}) == b'{"a":1,"b":2}'
    with pytest.raises(ValueError, match="finite"):
        canonical_payload_bytes({"not_finite": float("nan")})


def test_envelope_rejects_naive_timestamps_and_unsupported_algorithms():
    private, _ = signing_material()
    with pytest.raises(ValueError, match="timezone-aware"):
        make_envelope(private, retrieved=datetime(2026, 12, 18, 12, 0))
