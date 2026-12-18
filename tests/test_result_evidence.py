from datetime import datetime, timezone
import hashlib
import hmac
import json

import pytest

from omegaplus_engine.data.result_evidence import HMACResultEvidenceVerifier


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
