"""Cryptographically verify market- and artifact-bound release evidence.

This is a verification boundary, not a key-management service or deployment trigger.
Trusted public keys must come from an independently protected trust source.
"""
from __future__ import annotations

import base64
import binascii
from datetime import datetime, timezone
import json
from typing import Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .deployment_release_gate import ReleaseEvidence

_DOMAIN = b"OMEGAPLUS-RELEASE-EVIDENCE-V1\\x00"
_ENVELOPE_FIELDS = {"schema_version", "key_id", "payload_b64", "signature_b64"}
_PAYLOAD_FIELDS = {
    "schema_version", "market_id", "artifact_digest", "generated_at",
    "evidence", "holdout_samples", "brier_score", "calibration_error",
    "live_error_rate",
}


def _decode_b64(value: object, field: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} must be non-empty base64")
    try:
        decoded = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"{field} is invalid base64") from exc
    if base64.b64encode(decoded).decode("ascii") != value:
        raise ValueError(f"{field} is not canonical base64")
    return decoded


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def verify_signed_release_evidence(
    envelope_bytes: bytes,
    *,
    trusted_public_keys: Mapping[str, bytes],
    expected_market_id: str,
    expected_artifact_digest: str,
    now: datetime | None = None,
    max_age_seconds: int = 900,
) -> ReleaseEvidence:
    """Verify Ed25519 provenance and exact release binding before parsing metrics."""
    if not isinstance(envelope_bytes, bytes) or not envelope_bytes:
        raise ValueError("envelope_bytes must be non-empty bytes")
    if not isinstance(expected_market_id, str) or not expected_market_id.strip():
        raise ValueError("expected_market_id is required")
    if not isinstance(expected_artifact_digest, str) or not expected_artifact_digest.strip():
        raise ValueError("expected_artifact_digest is required")
    if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or max_age_seconds <= 0:
        raise ValueError("max_age_seconds must be a positive integer")
    instant = now or datetime.now(timezone.utc)
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    try:
        envelope = json.loads(envelope_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("release evidence envelope is not valid JSON") from exc
    if not isinstance(envelope, dict) or set(envelope) != _ENVELOPE_FIELDS:
        raise ValueError("release evidence envelope has an invalid schema")
    if envelope["schema_version"] != 1 or isinstance(envelope["schema_version"], bool):
        raise ValueError("unsupported release evidence envelope version")
    key_id = envelope["key_id"]
    if not isinstance(key_id, str) or not key_id.strip():
        raise ValueError("key_id must be non-empty")
    public_key = trusted_public_keys.get(key_id)
    if not isinstance(public_key, bytes) or len(public_key) != 32:
        raise ValueError("release evidence signing key is not trusted")

    payload_bytes = _decode_b64(envelope["payload_b64"], "payload_b64")
    signature = _decode_b64(envelope["signature_b64"], "signature_b64")
    if len(signature) != 64:
        raise ValueError("Ed25519 signature must be 64 bytes")
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(
            signature, _DOMAIN + payload_bytes
        )
    except (InvalidSignature, ValueError) as exc:
        raise ValueError("release evidence signature verification failed") from exc

    try:
        payload = json.loads(payload_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("signed release evidence payload is invalid JSON") from exc
    if not isinstance(payload, dict) or set(payload) != _PAYLOAD_FIELDS:
        raise ValueError("signed release evidence payload has an invalid schema")
    if payload["schema_version"] != 1 or isinstance(payload["schema_version"], bool):
        raise ValueError("unsupported signed release evidence version")
    if payload["market_id"] != expected_market_id:
        raise ValueError("signed release evidence market mismatch")
    if payload["artifact_digest"] != expected_artifact_digest:
        raise ValueError("signed release evidence artifact mismatch")
    if _canonical_json(payload) != payload_bytes:
        raise ValueError("signed release evidence payload is not canonical JSON")

    generated_at_raw = payload["generated_at"]
    if not isinstance(generated_at_raw, str):
        raise ValueError("generated_at must be an ISO-8601 string")
    try:
        generated_at = datetime.fromisoformat(generated_at_raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("generated_at is invalid") from exc
    if generated_at.tzinfo is None or generated_at.utcoffset() is None:
        raise ValueError("generated_at must be timezone-aware")
    age = (instant - generated_at).total_seconds()
    if age < 0 or age > max_age_seconds:
        raise ValueError("signed release evidence is stale or future-dated")

    evidence = payload["evidence"]
    if not isinstance(evidence, dict) or not evidence or any(
        not isinstance(name, str) or not name.strip() or type(value) is not bool
        for name, value in evidence.items()
    ):
        raise ValueError("evidence must map non-empty names to boolean results")
    samples = payload["holdout_samples"]
    if isinstance(samples, bool) or not isinstance(samples, int) or samples < 0:
        raise ValueError("holdout_samples must be a non-negative integer")

    metrics = {}
    for name in ("brier_score", "calibration_error", "live_error_rate"):
        value = payload[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
            raise ValueError(f"{name} must be a finite number in [0, 1]")
        metrics[name] = float(value)

    return ReleaseEvidence(
        artifact_digest=expected_artifact_digest,
        market_id=expected_market_id,
        generated_at=generated_at,
        evidence=dict(evidence),
        holdout_samples=samples,
        **metrics,
    )
