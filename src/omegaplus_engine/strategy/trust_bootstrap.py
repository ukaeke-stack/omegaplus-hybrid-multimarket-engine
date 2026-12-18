"""Offline-pinned, purpose-bound bootstrap for managed signing-root stores.

The bootstrap verification key is supplied out of band as a SHA-256
fingerprint. The corresponding private key must remain offline/HSM-controlled.
This module never generates or stores bootstrap private keys.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import sqlite3

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .provider_signing_roots import (
    ProviderSigningRootManager,
    SigningRootSnapshot,
    encode_signing_root_bundle,
    parse_signing_root_bundle,
)

BOOTSTRAP_PURPOSES = frozenset({"release_evidence", "deployment_authorization"})
_DOMAIN = b"OMEGAPLUS-TRUST-BOOTSTRAP-V1\x00"
_FIELDS = {
    "schema_version", "purpose", "store_id", "payload_b64",
    "signer_public_key_b64", "signature_b64",
}


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def _b64(value: object, field: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} must be non-empty base64")
    try:
        decoded = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError(f"{field} is invalid base64") from exc
    if base64.b64encode(decoded).decode("ascii") != value:
        raise ValueError(f"{field} is not canonical base64")
    return decoded


def verify_trust_bootstrap(
    raw: bytes,
    *,
    expected_purpose: str,
    expected_store_id: str,
    pinned_bootstrap_key_sha256: str,
) -> SigningRootSnapshot:
    """Verify offline bootstrap signature, purpose, store identity and root bundle."""
    if not isinstance(raw, bytes) or not raw or len(raw) > 300_000:
        raise ValueError("bootstrap bundle must be non-empty bytes no larger than 300 KB")
    if expected_purpose not in BOOTSTRAP_PURPOSES:
        raise ValueError("unsupported trust bootstrap purpose")
    if not isinstance(expected_store_id, str) or not expected_store_id.strip():
        raise ValueError("expected store ID is required")
    if (not isinstance(pinned_bootstrap_key_sha256, str)
            or len(pinned_bootstrap_key_sha256) != 64
            or any(ch not in "0123456789abcdef" for ch in pinned_bootstrap_key_sha256)):
        raise ValueError("pinned bootstrap key fingerprint must be lowercase SHA-256 hex")
    try:
        wrapper = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("bootstrap bundle must be UTF-8 JSON") from exc
    if not isinstance(wrapper, dict) or set(wrapper) != _FIELDS:
        raise ValueError("bootstrap envelope has unknown or missing fields")
    if type(wrapper["schema_version"]) is not int or wrapper["schema_version"] != 1:
        raise ValueError("unsupported bootstrap envelope schema")
    if wrapper["purpose"] != expected_purpose:
        raise ValueError("bootstrap purpose mismatch")
    if wrapper["store_id"] != expected_store_id:
        raise ValueError("bootstrap store identity mismatch")
    public = _b64(wrapper["signer_public_key_b64"], "signer_public_key_b64")
    if len(public) != 32:
        raise ValueError("bootstrap Ed25519 public key must be 32 bytes")
    fingerprint = hashlib.sha256(public).hexdigest()
    if not hashlib.compare_digest(fingerprint, pinned_bootstrap_key_sha256):
        raise ValueError("bootstrap signer fingerprint mismatch")
    payload = _b64(wrapper["payload_b64"], "payload_b64")
    signature = _b64(wrapper["signature_b64"], "signature_b64")
    if len(signature) != 64:
        raise ValueError("bootstrap Ed25519 signature must be 64 bytes")
    signed = _canonical({
        "schema_version": 1,
        "purpose": expected_purpose,
        "store_id": expected_store_id,
        "payload_b64": wrapper["payload_b64"],
        "signer_public_key_b64": wrapper["signer_public_key_b64"],
    })
    if _canonical(wrapper) != raw:
        raise ValueError("bootstrap envelope is not canonical JSON")
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(signature, _DOMAIN + signed)
    except (InvalidSignature, ValueError) as exc:
        raise ValueError("bootstrap signature rejected") from exc
    snapshot = parse_signing_root_bundle(payload)
    if snapshot.store_id != expected_store_id:
        raise ValueError("root payload store identity mismatch")
    if _canonical(json.loads(payload.decode("utf-8"))) != payload:
        raise ValueError("root payload is not canonical JSON")
    return snapshot


def open_bootstrapped_signing_roots(
    raw: bytes,
    *,
    expected_purpose: str,
    expected_store_id: str,
    pinned_bootstrap_key_sha256: str,
    database: str,
) -> ProviderSigningRootManager:
    """Open a managed root store only after out-of-band bootstrap verification."""
    snapshot = verify_trust_bootstrap(
        raw,
        expected_purpose=expected_purpose,
        expected_store_id=expected_store_id,
        pinned_bootstrap_key_sha256=pinned_bootstrap_key_sha256,
    )
    return ProviderSigningRootManager(snapshot, database=database)


def encode_trust_bootstrap(
    snapshot: SigningRootSnapshot,
    *,
    purpose: str,
    signer,
    signer_public_key: bytes,
) -> bytes:
    """Offline ceremony/test helper; caller supplies an externally held signer."""
    if purpose not in BOOTSTRAP_PURPOSES:
        raise ValueError("unsupported trust bootstrap purpose")
    if not isinstance(signer_public_key, bytes) or len(signer_public_key) != 32:
        raise ValueError("bootstrap signer public key must be 32 bytes")
    public_b64 = base64.b64encode(signer_public_key).decode("ascii")
    payload = encode_signing_root_bundle(snapshot)
    unsigned = {
        "schema_version": 1,
        "purpose": purpose,
        "store_id": snapshot.store_id,
        "payload_b64": base64.b64encode(payload).decode("ascii"),
        "signer_public_key_b64": public_b64,
    }
    signature = signer.sign(_DOMAIN + _canonical(unsigned))
    return _canonical({**unsigned, "signature_b64": base64.b64encode(signature).decode("ascii")})
