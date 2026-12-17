"""Externally trusted HMAC attestations for cluster assignment artifacts.

Trust keys must be supplied by the caller from an out-of-band trusted
configuration. Keys and signatures are never embedded in the assignment
artifact. This verifies an issuer's attestation, not the truth of the issuer's
underlying claims or cross-window semantic cluster identity.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
import hashlib
import hmac
import json

_SCOPE = "cluster_assignment_artifact_v1"
_FIELDS = {"scope", "issuer", "artifact_fingerprint", "issued_at_utc", "signature"}


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def _timestamp(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("issued_at_utc must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("issued_at_utc must be a timezone-aware ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("issued_at_utc must be a timezone-aware ISO-8601 timestamp")
    return parsed.isoformat().replace("+00:00", "Z")


def verify_cluster_assignment_attestation(
    attestation: Mapping,
    artifact: Mapping,
    trusted_issuers: Mapping[str, bytes],
) -> str:
    """Verify a detached issuer signature against caller-supplied trust keys."""
    if not isinstance(attestation, Mapping) or set(attestation) != _FIELDS:
        raise ValueError("attestation does not match the exact schema")
    if not isinstance(trusted_issuers, Mapping):
        raise ValueError("trusted_issuers must be an issuer-to-key mapping")
    issuer = attestation.get("issuer")
    if not isinstance(issuer, str) or not issuer.strip():
        raise ValueError("attestation issuer must be non-empty")
    issuer = issuer.strip()
    key = trusted_issuers.get(issuer)
    if not isinstance(key, bytes) or len(key) < 32:
        raise ValueError("attestation issuer is not present in trusted key configuration")
    if attestation.get("scope") != _SCOPE:
        raise ValueError("unsupported attestation scope")
    fingerprint = artifact.get("assignment_fingerprint") if isinstance(artifact, Mapping) else None
    if not isinstance(fingerprint, str) or attestation.get("artifact_fingerprint") != fingerprint:
        raise ValueError("attestation does not bind the supplied assignment artifact")
    payload = {
        "scope": _SCOPE,
        "issuer": issuer,
        "artifact_fingerprint": fingerprint,
        "issued_at_utc": _timestamp(attestation.get("issued_at_utc")),
    }
    expected = hmac.new(key, _canonical(payload), hashlib.sha256).hexdigest()
    signature = attestation.get("signature")
    if not isinstance(signature, str) or not hmac.compare_digest(signature, expected):
        raise ValueError("cluster assignment attestation signature is invalid")
    return issuer
