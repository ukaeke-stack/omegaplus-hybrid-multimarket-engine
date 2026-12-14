"""Provider-signed import manifest verification using Ed25519.

Trusted public keys must be provisioned out-of-band. Multiple key IDs may be
active for one source during rotation; revoked or out-of-validity keys fail
closed. This verifies signature authenticity, not the truth of provider data.
"""
from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


SIGNATURE_ALGORITHM = "Ed25519"
SIGNATURE_DOMAIN = "omegaplus.provider-import-manifest.v1"


@dataclass(frozen=True, slots=True)
class TrustedSourceKey:
    key_id: str
    source_id: str
    public_key_base64: str
    valid_from_utc: str
    valid_until_utc: str | None = None
    revoked: bool = False


def _parse_utc(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def manifest_signing_message(
    manifest: dict[str, Any], *, key_id: str, signed_at_utc: str
) -> bytes:
    """Return the canonical, domain-separated bytes providers must sign."""
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be an object")
    source_id = manifest.get("source_id")
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("manifest source_id must be non-empty")
    if not isinstance(key_id, str) or not key_id.strip():
        raise ValueError("key_id must be non-empty")
    signed_at = _parse_utc(signed_at_utc, "signed_at_utc")
    manifest_bytes = json.dumps(
        manifest, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")
    payload = {
        "domain": SIGNATURE_DOMAIN,
        "algorithm": SIGNATURE_ALGORITHM,
        "key_id": key_id,
        "source_id": source_id,
        "signed_at_utc": signed_at.isoformat().replace("+00:00", "Z"),
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
    }
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")


def verify_provider_manifest_signature(
    manifest: dict[str, Any],
    signature_envelope: dict[str, Any],
    trusted_keys: dict[str, TrustedSourceKey],
) -> None:
    """Verify provider signature and trusted-key status; raise ValueError on failure.

    Key rotation is represented by distinct key IDs for the same source. The
    verifier accepts only the selected trusted key during its validity window.
    """
    if not isinstance(signature_envelope, dict):
        raise ValueError("signature envelope must be an object")
    if signature_envelope.get("algorithm") != SIGNATURE_ALGORITHM:
        raise ValueError("unsupported provider signature algorithm")
    key_id = signature_envelope.get("key_id")
    key = trusted_keys.get(key_id) if isinstance(key_id, str) else None
    if key is None:
        raise ValueError("provider signing key is not trusted")
    if key.revoked:
        raise ValueError("provider signing key has been revoked")
    if manifest.get("source_id") != key.source_id:
        raise ValueError("manifest source_id does not match signing key")
    signed_at = _parse_utc(signature_envelope.get("signed_at_utc"), "signed_at_utc")
    valid_from = _parse_utc(key.valid_from_utc, "key.valid_from_utc")
    valid_until = (
        _parse_utc(key.valid_until_utc, "key.valid_until_utc")
        if key.valid_until_utc else None
    )
    if valid_until is not None and valid_until <= valid_from:
        raise ValueError("trusted key validity interval is invalid")
    if signed_at < valid_from or (valid_until is not None and signed_at >= valid_until):
        raise ValueError("signature timestamp is outside the trusted key validity window")

    try:
        public_bytes = base64.b64decode(key.public_key_base64, validate=True)
        signature = base64.b64decode(signature_envelope.get("signature_base64", ""), validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("public key or signature is not valid base64") from exc
    if len(public_bytes) != 32:
        raise ValueError("Ed25519 public key must contain exactly 32 bytes")
    if len(signature) != 64:
        raise ValueError("Ed25519 signature must contain exactly 64 bytes")

    message = manifest_signing_message(
        manifest, key_id=key_id, signed_at_utc=signature_envelope["signed_at_utc"]
    )
    try:
        Ed25519PublicKey.from_public_bytes(public_bytes).verify(signature, message)
    except InvalidSignature as exc:
        raise ValueError("provider manifest signature verification failed") from exc
