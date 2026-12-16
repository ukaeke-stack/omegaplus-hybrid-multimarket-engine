from datetime import datetime, timezone
import hashlib
import hmac

import pytest

from omegaplus_engine.data.result_evidence import HMACResultEvidenceVerifier

NOW = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
SECRET = b"provider-signing-secret-material-32-bytes-minimum"
SOURCE = "provider-a"
KEY_ID = "results-v1"


def signed(body=b'{"fixture_id":"fx-1","status":"finished"}', *, timestamp=None):
    stamp = str(int(timestamp or NOW.timestamp()))
    signature = hmac.new(SECRET, stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return stamp, signature, body


def verifier(**kwargs):
    return HMACResultEvidenceVerifier({(SOURCE, KEY_ID): SECRET}, **kwargs)


def test_valid_signed_payload_returns_provenance_and_exact_body_hash():
    stamp, signature, body = signed()
    result = verifier().verify(source_id=SOURCE, key_id=KEY_ID, timestamp=stamp,
                               signature_hex=signature, raw_body=body, now=NOW)
    assert result.source_id == SOURCE
    assert result.key_id == KEY_ID
    assert result.timestamp_header == stamp
    assert result.signature_hex == signature
    assert result.payload == {"fixture_id": "fx-1", "status": "finished"}
    assert result.payload_sha256 == "sha256:" + hashlib.sha256(body).hexdigest()
    assert result.verified_at_utc == NOW


def test_rejects_unknown_source_or_key_identity():
    stamp, signature, body = signed()
    with pytest.raises(PermissionError, match="not trusted"):
        verifier().verify(source_id="unknown", key_id=KEY_ID, timestamp=stamp,
                          signature_hex=signature, raw_body=body, now=NOW)
    with pytest.raises(PermissionError, match="not trusted"):
        verifier().verify(source_id=SOURCE, key_id="retired", timestamp=stamp,
                          signature_hex=signature, raw_body=body, now=NOW)


def test_rejects_modified_body_and_invalid_signature():
    stamp, signature, body = signed()
    with pytest.raises(PermissionError, match="verification failed"):
        verifier().verify(source_id=SOURCE, key_id=KEY_ID, timestamp=stamp,
                          signature_hex=signature, raw_body=body + b" ", now=NOW)
    with pytest.raises(ValueError, match="hexadecimal HMAC"):
        verifier().verify(source_id=SOURCE, key_id=KEY_ID, timestamp=stamp,
                          signature_hex="not-a-signature", raw_body=body, now=NOW)


def test_rejects_stale_and_future_timestamps():
    old_stamp, old_sig, body = signed(timestamp=NOW.timestamp() - 301)
    future_stamp, future_sig, _ = signed(timestamp=NOW.timestamp() + 301)
    for stamp, signature in ((old_stamp, old_sig), (future_stamp, future_sig)):
        with pytest.raises(PermissionError, match="outside the accepted window"):
            verifier().verify(source_id=SOURCE, key_id=KEY_ID, timestamp=stamp,
                              signature_hex=signature, raw_body=body, now=NOW)


def test_rejects_duplicate_json_keys_and_non_object_payloads():
    for body in (b'{"score":1,"score":2}', b'[{"score":1}]'):
        stamp, signature, _ = signed(body=body)
        with pytest.raises(ValueError):
            verifier().verify(source_id=SOURCE, key_id=KEY_ID, timestamp=stamp,
                              signature_hex=signature, raw_body=body, now=NOW)


def test_rejects_invalid_key_configuration_and_oversized_payload():
    with pytest.raises(ValueError, match="32 bytes"):
        HMACResultEvidenceVerifier({(SOURCE, KEY_ID): b"short"})
    stamp, signature, body = signed()
    with pytest.raises(ValueError, match="size limit"):
        verifier(max_body_bytes=4).verify(source_id=SOURCE, key_id=KEY_ID,
            timestamp=stamp, signature_hex=signature, raw_body=body, now=NOW)


def test_rejects_empty_body_and_malformed_timestamp():
    stamp, signature, body = signed()
    with pytest.raises(ValueError, match="non-empty bytes"):
        verifier().verify(source_id=SOURCE, key_id=KEY_ID, timestamp=stamp,
                          signature_hex=signature, raw_body=b"", now=NOW)
    with pytest.raises(ValueError, match="Unix epoch"):
        verifier().verify(source_id=SOURCE, key_id=KEY_ID, timestamp="not-a-time",
                          signature_hex=signature, raw_body=body, now=NOW)
