"""Export portable, content-addressable audit checkpoint envelopes.

The envelope contains digests and reviewer metadata, never provider response
bodies or credentials. Its digest is not a signature; store it independently.
"""
from __future__ import annotations

import hashlib
import json
from contextlib import closing


def _canonical(value: dict) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")


def export_provider_audit_checkpoint(registry, *, checkpoint_id: int | None = None) -> dict:
    """Return a deterministic envelope suitable for independent external storage."""
    if checkpoint_id is not None and (
        isinstance(checkpoint_id, bool) or not isinstance(checkpoint_id, int)
        or checkpoint_id < 1
    ):
        raise ValueError("checkpoint_id must be a positive integer")
    with closing(registry._connect()) as db:
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            ("provider_audit_integrity_checkpoints",),
        ).fetchone()
        if exists is None:
            raise LookupError("no integrity checkpoints exist")
        if checkpoint_id is None:
            row = db.execute(
                "SELECT * FROM provider_audit_integrity_checkpoints ORDER BY checkpoint_id DESC LIMIT 1"
            ).fetchone()
        else:
            row = db.execute(
                "SELECT * FROM provider_audit_integrity_checkpoints WHERE checkpoint_id=?",
                (checkpoint_id,),
            ).fetchone()
    if row is None:
        raise LookupError("integrity checkpoint does not exist")
    try:
        manifest = json.loads(row["ledger_manifest_json"])
    except (TypeError, ValueError) as exc:
        raise ValueError("stored checkpoint manifest is malformed") from exc
    if not isinstance(manifest, dict):
        raise ValueError("stored checkpoint manifest is malformed")
    payload = {
        "format": "omegaplus-provider-audit-checkpoint",
        "format_version": 1,
        "checkpoint_id": row["checkpoint_id"],
        "reviewer_id": row["reviewer_id"],
        "reason": row["reason"],
        "created_at_utc": row["created_at_utc"],
        "ledger_manifest": manifest,
    }
    digest = hashlib.sha256(_canonical(payload)).hexdigest()
    return {**payload, "envelope_sha256": digest}


def verify_exported_provider_audit_checkpoint(envelope: dict) -> dict:
    """Check envelope structure and digest; does not establish who created it."""
    if not isinstance(envelope, dict):
        raise ValueError("checkpoint envelope must be a mapping")
    supplied = envelope.get("envelope_sha256")
    payload = {key: value for key, value in envelope.items() if key != "envelope_sha256"}
    required = {
        "format", "format_version", "checkpoint_id", "reviewer_id",
        "reason", "created_at_utc", "ledger_manifest",
    }
    if set(payload) != required:
        return {"valid": False, "reason": "invalid_envelope_fields"}
    if payload.get("format") != "omegaplus-provider-audit-checkpoint" or payload.get("format_version") != 1:
        return {"valid": False, "reason": "unsupported_format"}
    if (isinstance(payload.get("checkpoint_id"), bool)
            or not isinstance(payload.get("checkpoint_id"), int)
            or payload["checkpoint_id"] < 1):
        return {"valid": False, "reason": "invalid_checkpoint_id"}
    if not all(isinstance(payload.get(key), str) and payload[key].strip()
               for key in ("reviewer_id", "reason", "created_at_utc")):
        return {"valid": False, "reason": "invalid_metadata"}
    if not isinstance(payload.get("ledger_manifest"), dict):
        return {"valid": False, "reason": "invalid_manifest"}
    if not isinstance(supplied, str) or len(supplied) != 64:
        return {"valid": False, "reason": "invalid_digest"}
    expected = hashlib.sha256(_canonical(payload)).hexdigest()
    return {
        "valid": supplied == expected,
        "reason": "valid" if supplied == expected else "digest_mismatch",
        "envelope_sha256": expected,
    }
