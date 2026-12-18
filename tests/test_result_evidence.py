from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json

import pytest

from omegaplus_engine.data.result_evidence import (
    HMACResultEvidenceVerifier, HMACSigningKey,
)

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
SECRET = b"provider-a-secret-material-at-least-32-bytes"


def signed(raw: bytes, timestamp: str, secret: bytes = SECRET) -> str:
    return hmac.new(secret, timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()


def verifier():
    return HMACResultEvidenceVerifier({("provider-a", "key-1"): SECRET})


def test_verifies_timestamp_bound_hmac_and_preserves_raw_payload():
    raw = json.dumps({"fixture": "fx-1", "status": "FT"}).encode()
    timestamp = str(int(NOW.timestamp()))
    result = verifier().verify(
        source_id="provider-a", key_id="key-1", timestamp=timestamp,
        signature_hex=signed(raw, timestamp), raw_body=raw, now=NOW,
    )
    assert result.verification == "verified"
    assert result.source_id == "provider-a"
    assert result.payload == {"fixture": "fx-1", "status": "FT"}
    assert result.raw_body == raw
    assert result.payload_sha256 == hashlib.sha256(raw).hexdigest()
    assert result.key_registry_version is None


def test_rejects_modified_body_and_unknown_key():
    raw = b'{"score":[2,1]}'
    timestamp = str(int(NOW.timestamp()))
    with pytest.raises(PermissionError, match="HMAC verification"):
        verifier().verify(
            source_id="provider-a", key_id="key-1", timestamp=timestamp,
            signature_hex=signed(raw, timestamp), raw_body=b'{"score":[3,1]}', now=NOW,
        )
    with pytest.raises(PermissionError, match="unknown"):
        verifier().verify(
            source_id="provider-a", key_id="missing", timestamp=timestamp,
            signature_hex=signed(raw, timestamp), raw_body=raw, now=NOW,
        )


def test_rejects_stale_timestamp_and_malformed_authenticated_json():
    stale = str(int(NOW.timestamp()) - 301)
    with pytest.raises(PermissionError, match="clock-skew"):
        verifier().verify(
            source_id="provider-a", key_id="key-1", timestamp=stale,
            signature_hex=signed(b"{}", stale), raw_body=b"{}", now=NOW,
        )
    timestamp = str(int(NOW.timestamp()))
    raw = b"not-json"
    with pytest.raises(ValueError, match="valid UTF-8 JSON"):
        verifier().verify(
            source_id="provider-a", key_id="key-1", timestamp=timestamp,
            signature_hex=signed(raw, timestamp), raw_body=raw, now=NOW,
        )


def key(*, key_id="key-a", secret=SECRET, valid_from=NOW-timedelta(days=1),
        valid_until=NOW+timedelta(days=1), revoked=None):
    return HMACSigningKey(
        source_id="provider-a", key_id=key_id, secret=secret,
        valid_from_utc=valid_from, valid_until_utc=valid_until,
        revoked_at_utc=revoked, provenance="operator-approved-test-fixture",
    )


def test_versioned_keyring_records_registry_version_and_supports_rotation():
    old_secret = b"old-provider-key-material-at-least-32-bytes"
    new_secret = b"new-provider-key-material-at-least-32-bytes"
    keys = (
        key(key_id="key-old", secret=old_secret, valid_until=NOW),
        key(key_id="key-new", secret=new_secret, valid_from=NOW),
    )
    engine = HMACResultEvidenceVerifier(keys, key_registry_version="result-keys-v2")
    raw = b'{"fixture":"fx-1","status":"FT","score":[2,1]}'
    timestamp = str(int(NOW.timestamp()))
    evidence = engine.verify(
        source_id="provider-a", key_id="key-new", timestamp=timestamp,
        signature_hex=signed(raw, timestamp, new_secret), raw_body=raw, now=NOW,
    )
    assert evidence.key_registry_version == "result-keys-v2"
    with pytest.raises(PermissionError, match="validity window"):
        engine.verify(
            source_id="provider-a", key_id="key-old", timestamp=timestamp,
            signature_hex=signed(raw, timestamp, old_secret), raw_body=raw, now=NOW,
        )


def test_versioned_keyring_rejects_revoked_and_unknown_keys():
    revoked = key(key_id="revoked", revoked=NOW-timedelta(seconds=1))
    engine = HMACResultEvidenceVerifier((revoked,), key_registry_version="result-keys-v3")
    raw = b'{"fixture":"fx-1","status":"FT","score":[2,1]}'
    timestamp = str(int(NOW.timestamp()))
    with pytest.raises(PermissionError, match="revoked"):
        engine.verify(
            source_id="provider-a", key_id="revoked", timestamp=timestamp,
            signature_hex=signed(raw, timestamp), raw_body=raw, now=NOW,
        )
    with pytest.raises(PermissionError, match="unknown"):
        engine.verify(
            source_id="provider-a", key_id="missing", timestamp=timestamp,
            signature_hex=signed(raw, timestamp), raw_body=raw, now=NOW,
        )


def test_versioned_keyring_requires_version_and_unique_key_ids():
    with pytest.raises(ValueError, match="require key_registry_version"):
        HMACResultEvidenceVerifier((key(),))
    with pytest.raises(ValueError, match="duplicate"):
        HMACResultEvidenceVerifier((key(), key()), key_registry_version="v1")
