import base64
import json
from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.strategy.release_evidence import (
    _DOMAIN, verify_signed_release_evidence,
)

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
MARKET = "over_2_5"
DIGEST = "a" * 64


def make_envelope(private=None, **changes):
    private = private or Ed25519PrivateKey.generate()
    payload = {
        "schema_version": 1,
        "market_id": MARKET,
        "artifact_digest": DIGEST,
        "generated_at": "2026-12-18T11:59:00Z",
        "evidence": {"chronological_holdout": True, "market_contract": True},
        "holdout_samples": 700,
        "brier_score": 0.18,
        "calibration_error": 0.03,
        "live_error_rate": 0.01,
    }
    payload.update(changes)
    payload_bytes = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode()
    signature = private.sign(_DOMAIN + payload_bytes)
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    envelope = {
        "schema_version": 1,
        "key_id": "release-key-1",
        "payload_b64": base64.b64encode(payload_bytes).decode(),
        "signature_b64": base64.b64encode(signature).decode(),
    }
    return json.dumps(envelope, sort_keys=True).encode(), {"release-key-1": public}, private


def verify(raw, keys, **kwargs):
    return verify_signed_release_evidence(
        raw, trusted_public_keys=keys, expected_market_id=MARKET,
        expected_artifact_digest=DIGEST, now=NOW, **kwargs,
    )


def test_valid_signed_evidence_is_verified_and_converted():
    raw, keys, _ = make_envelope()
    result = verify(raw, keys)
    assert result.market_id == MARKET
    assert result.artifact_digest == DIGEST
    assert result.holdout_samples == 700
    assert result.evidence["chronological_holdout"] is True


def test_unknown_signer_is_rejected():
    raw, _, _ = make_envelope()
    with pytest.raises(ValueError, match="not trusted"):
        verify(raw, {})


def test_tampered_payload_is_rejected():
    raw, keys, _ = make_envelope()
    envelope = json.loads(raw)
    payload = json.loads(base64.b64decode(envelope["payload_b64"]))
    payload["brier_score"] = 0.01
    envelope["payload_b64"] = base64.b64encode(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).decode()
    with pytest.raises(ValueError, match="signature verification failed"):
        verify(json.dumps(envelope).encode(), keys)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"market_id": "btts"}, "market mismatch"),
        ({"artifact_digest": "b" * 64}, "artifact mismatch"),
        ({"holdout_samples": True}, "holdout_samples"),
        ({"evidence": {"chronological_holdout": 1}}, "evidence must map"),
        ({"brier_score": float("nan")}, "Out of range float values"),
    ],
)
def test_invalid_signed_claims_are_rejected(changes, message):
    raw, keys, _ = make_envelope(**changes)
    with pytest.raises((ValueError, ValueError), match=message):
        verify(raw, keys)


def test_stale_and_future_dated_signed_evidence_are_rejected():
    raw, keys, _ = make_envelope(generated_at="2026-12-18T11:00:00Z")
    with pytest.raises(ValueError, match="stale or future-dated"):
        verify(raw, keys, max_age_seconds=30)
    raw, keys, _ = make_envelope(generated_at="2026-12-18T12:01:00Z")
    with pytest.raises(ValueError, match="stale or future-dated"):
        verify(raw, keys)


def test_noncanonical_signed_payload_is_rejected():
    raw, keys, private = make_envelope()
    envelope = json.loads(raw)
    payload = json.loads(base64.b64decode(envelope["payload_b64"]))
    noncanonical = json.dumps(payload, indent=2).encode()
    envelope["payload_b64"] = base64.b64encode(noncanonical).decode()
    envelope["signature_b64"] = base64.b64encode(private.sign(_DOMAIN + noncanonical)).decode()
    with pytest.raises(ValueError, match="not canonical JSON"):
        verify(json.dumps(envelope).encode(), keys)


def test_envelope_rejects_unknown_fields():
    raw, keys, _ = make_envelope()
    envelope = json.loads(raw)
    envelope["approved"] = True
    with pytest.raises(ValueError, match="invalid schema"):
        verify(json.dumps(envelope).encode(), keys)
