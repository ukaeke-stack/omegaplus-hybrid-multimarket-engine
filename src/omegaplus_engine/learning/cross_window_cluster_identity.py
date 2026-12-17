"""Signed assertion of shared cross-window cluster identity semantics.

A valid signature proves only that a configured issuer made this assertion.
It does not independently prove the assertion is true.
"""
from __future__ import annotations

from collections.abc import Mapping, Set
from datetime import datetime
import hashlib
import hmac
import json

_SCOPE = "omegaplus_cross_window_cluster_identity_v1"
_FIELDS = {
    "scope", "issuer", "earlier_assignment_fingerprint",
    "later_assignment_fingerprint", "identity_namespace",
    "identity_contract_version", "stable_cluster_ids",
    "issued_at_utc", "signature",
}


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def verify_cross_window_cluster_identity_contract(
    attestation: Mapping,
    earlier_artifact: Mapping,
    later_artifact: Mapping,
    trusted_issuers: Mapping[str, bytes],
) -> dict:
    """Verify issuer-signed assertion that IDs share one defined semantic namespace."""
    if not isinstance(attestation, Mapping) or set(attestation) != _FIELDS:
        raise ValueError("identity contract attestation does not match exact schema")
    if not isinstance(trusted_issuers, Mapping):
        raise ValueError("trusted_issuers must be an issuer-to-key mapping")
    issuer = attestation.get("issuer")
    if not isinstance(issuer, str) or not issuer.strip():
        raise ValueError("identity contract issuer must be non-empty")
    issuer = issuer.strip()
    key = trusted_issuers.get(issuer)
    if not isinstance(key, bytes) or len(key) < 32:
        raise ValueError("identity contract issuer is not trusted")
    if attestation.get("scope") != _SCOPE:
        raise ValueError("unsupported cross-window identity contract scope")

    earlier_fp = earlier_artifact.get("assignment_fingerprint")
    later_fp = later_artifact.get("assignment_fingerprint")
    if (attestation.get("earlier_assignment_fingerprint") != earlier_fp
            or attestation.get("later_assignment_fingerprint") != later_fp):
        raise ValueError("identity contract does not bind both assignment artifacts")

    namespace = attestation.get("identity_namespace")
    version = attestation.get("identity_contract_version")
    if not isinstance(namespace, str) or not namespace.strip() or len(namespace) > 200:
        raise ValueError("identity_namespace must be non-empty and at most 200 characters")
    if not isinstance(version, str) or not version.strip() or len(version) > 100:
        raise ValueError("identity_contract_version must be non-empty and at most 100 characters")

    declared_ids = attestation.get("stable_cluster_ids")
    if (not isinstance(declared_ids, list) or not declared_ids
            or any(not isinstance(item, str) or not item.strip() for item in declared_ids)
            or declared_ids != sorted(set(declared_ids))):
        raise ValueError("stable_cluster_ids must be a sorted unique non-empty string list")
    earlier_ids = set(earlier_artifact.get("assignments", {}).values())
    later_ids = set(later_artifact.get("assignments", {}).values())
    if set(declared_ids) != earlier_ids or set(declared_ids) != later_ids:
        raise ValueError("identity contract cluster IDs must exactly match both artifacts")

    issued = attestation.get("issued_at_utc")
    if not isinstance(issued, str):
        raise ValueError("issued_at_utc must be timezone-aware ISO-8601")
    try:
        parsed = datetime.fromisoformat(issued.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("issued_at_utc must be timezone-aware ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("issued_at_utc must be timezone-aware ISO-8601")
    issued = parsed.isoformat().replace("+00:00", "Z")

    payload = {
        "scope": _SCOPE, "issuer": issuer,
        "earlier_assignment_fingerprint": earlier_fp,
        "later_assignment_fingerprint": later_fp,
        "identity_namespace": namespace.strip(),
        "identity_contract_version": version.strip(),
        "stable_cluster_ids": declared_ids,
        "issued_at_utc": issued,
    }
    expected = hmac.new(key, _canonical(payload), hashlib.sha256).hexdigest()
    signature = attestation.get("signature")
    if not isinstance(signature, str) or not hmac.compare_digest(signature, expected):
        raise ValueError("cross-window identity contract signature is invalid")
    return {
        "issuer": issuer,
        "identity_namespace": namespace.strip(),
        "identity_contract_version": version.strip(),
        "stable_cluster_count": len(declared_ids),
    }
