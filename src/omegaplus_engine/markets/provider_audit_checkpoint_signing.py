"""Injectable signing boundary for portable provider audit checkpoints.

Private keys and trust policy remain outside this package. The module accepts
signer/verifier adapters and never creates keys or performs network access.
"""
from __future__ import annotations

import base64
import hashlib
import json
from typing import Protocol

from .provider_audit_checkpoint_export import verify_exported_provider_audit_checkpoint


_ALLOWED_ALGORITHMS = frozenset({"Ed25519"})
_FORMAT = "omegaplus-provider-audit-signed-checkpoint"
_VERSION = 1


class CheckpointSigner(Protocol):
    """Adapter backed by an independently controlled KMS/HSM or signing service."""

    def sign(self, message: bytes) -> bytes: ...


class CheckpointVerifier(Protocol):
    """Adapter must enforce key lookup, status/revocation, and signature validity."""

    def verify(self, message: bytes, signature: bytes, *, key_id: str,
               algorithm: str) -> bool: ...


def _canonical(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def sign_exported_provider_audit_checkpoint(
    envelope: dict, *, signer: CheckpointSigner, key_id: str, algorithm: str = "Ed25519",
) -> dict:
    """Sign an already-exported checkpoint; no private key is accepted or stored."""
    integrity = verify_exported_provider_audit_checkpoint(envelope)
    if not integrity.get("valid"):
        raise ValueError("only a valid exported checkpoint can be signed")
    if algorithm not in _ALLOWED_ALGORITHMS:
        raise ValueError("unsupported signing algorithm")
    if not isinstance(key_id, str) or not key_id.strip():
        raise ValueError("key_id is required")
    if signer is None or not callable(getattr(signer, "sign", None)):
        raise ValueError("a signing adapter is required")
    payload = {
        "format": _FORMAT,
        "format_version": _VERSION,
        "algorithm": algorithm,
        "key_id": key_id.strip(),
        "checkpoint": envelope,
    }
    signature = signer.sign(_canonical(payload))
    if not isinstance(signature, bytes) or not signature:
        raise ValueError("signing adapter returned an invalid signature")
    return {**payload, "signature_base64": base64.b64encode(signature).decode("ascii")}


def verify_signed_provider_audit_checkpoint(
    signed_envelope: dict, *, verifier: CheckpointVerifier,
) -> dict:
    """Verify signature through an external trust adapter; fail closed on all errors."""
    required = {"format", "format_version", "algorithm", "key_id",
                "checkpoint", "signature_base64"}
    if not isinstance(signed_envelope, dict) or set(signed_envelope) != required:
        return {"valid": False, "reason": "invalid_signed_envelope_fields"}
    if (signed_envelope.get("format") != _FORMAT
            or signed_envelope.get("format_version") != _VERSION):
        return {"valid": False, "reason": "unsupported_signed_format"}
    algorithm = signed_envelope.get("algorithm")
    if algorithm not in _ALLOWED_ALGORITHMS:
        return {"valid": False, "reason": "unsupported_algorithm"}
    key_id = signed_envelope.get("key_id")
    if not isinstance(key_id, str) or not key_id.strip():
        return {"valid": False, "reason": "invalid_key_id"}
    checkpoint = signed_envelope.get("checkpoint")
    integrity = verify_exported_provider_audit_checkpoint(checkpoint)
    if not integrity.get("valid"):
        return {"valid": False, "reason": "checkpoint_integrity_failure"}
    try:
        signature = base64.b64decode(signed_envelope["signature_base64"], validate=True)
    except (TypeError, ValueError):
        return {"valid": False, "reason": "invalid_signature_encoding"}
    if not signature:
        return {"valid": False, "reason": "empty_signature"}
    if verifier is None or not callable(getattr(verifier, "verify", None)):
        return {"valid": False, "reason": "verifier_unavailable"}
    payload = {key: signed_envelope[key] for key in
               ("format", "format_version", "algorithm", "key_id", "checkpoint")}
    try:
        valid = verifier.verify(_canonical(payload), signature,
                                key_id=key_id, algorithm=algorithm)
    except Exception:
        return {"valid": False, "reason": "verification_error"}
    return {
        "valid": valid is True,
        "reason": "valid" if valid is True else "signature_invalid_or_key_untrusted",
        "key_id": key_id,
        "algorithm": algorithm,
        "checkpoint_sha256": hashlib.sha256(_canonical(checkpoint)).hexdigest(),
    }
