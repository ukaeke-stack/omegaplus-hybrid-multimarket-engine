"""Independent integrity checks for persisted provider-rights provenance.

This audit verifies that persisted authorization metadata reconstructs the
stored digest. It does not verify that cited permission documents are genuine,
legally sufficient, or applicable to the actual provider data.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
from typing import Iterable, Mapping


_PURPOSES = frozenset({"collection", "retention", "model_training", "product_display", "redistribution"})

_REQUIRED = (
    "source", "approval_reference", "rights_review_reference",
    "authorization_valid_from_utc", "authorization_valid_until_utc",
    "terms_version", "reviewer_id", "reviewed_at_utc",
    "authorization_fingerprint", "approved_competitions_json",
    "permitted_purposes_json",
)


def _canonical_timestamp(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} is missing")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.isoformat()


def _scope_array(value: object, field: str) -> list[str]:
    if not isinstance(value, str):
        raise ValueError(f"{field} is missing")
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{field} is invalid JSON") from exc
    if (
        not isinstance(parsed, list)
        or not parsed
        or any(not isinstance(item, str) or not item.strip() or item != item.strip() for item in parsed)
        or parsed != sorted(set(parsed))
    ):
        raise ValueError(f"{field} must be a non-empty sorted unique string array")
    if field == "permitted_purposes_json" and not set(parsed) <= _PURPOSES:
        raise ValueError("permitted_purposes_json contains an unsupported purpose")
    return parsed


def reconstruct_authorization_fingerprint(row: Mapping[str, object]) -> str:
    """Rebuild the ProviderAuthorization digest from one persisted observation."""
    if not isinstance(row, Mapping):
        raise ValueError("row must be a mapping")
    missing = [field for field in _REQUIRED if row.get(field) is None]
    if missing:
        raise ValueError("authorization provenance is incomplete: " + ", ".join(missing))
    text_fields = (
        "source", "approval_reference", "rights_review_reference",
        "terms_version", "reviewer_id",
    )
    for field in text_fields:
        if not isinstance(row[field], str) or not row[field].strip():
            raise ValueError(f"{field} must be a non-empty string")
    competitions = _scope_array(row["approved_competitions_json"], "approved_competitions_json")
    purposes = _scope_array(row["permitted_purposes_json"], "permitted_purposes_json")
    start = _canonical_timestamp(row["authorization_valid_from_utc"], "authorization_valid_from_utc")
    end = _canonical_timestamp(row["authorization_valid_until_utc"], "authorization_valid_until_utc")
    reviewed = _canonical_timestamp(row["reviewed_at_utc"], "reviewed_at_utc")
    start_dt = datetime.fromisoformat(start)
    end_dt = datetime.fromisoformat(end)
    reviewed_dt = datetime.fromisoformat(reviewed)
    if end_dt <= start_dt:
        raise ValueError("authorization validity interval is not increasing")
    if reviewed_dt > start_dt:
        raise ValueError("authorization review occurs after its effective start")
    canonical = {
        "source_name": row["source"],
        "approval_reference": row["approval_reference"],
        "rights_review_reference": row["rights_review_reference"],
        "terms_version": row["terms_version"],
        "effective_from_utc": start,
        "effective_until_utc": end,
        "approved_competitions": competitions,
        "permitted_purposes": purposes,
        "reviewer_id": row["reviewer_id"],
        "reviewed_at_utc": reviewed,
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def audit_authorization_provenance(rows: Iterable[Mapping[str, object]]) -> dict[str, object]:
    """Classify legacy rows and verify every row carrying authorization metadata."""
    if isinstance(rows, (str, bytes, bytearray)):
        raise ValueError("rows must be an iterable of observation mappings")
    totals = {"rows_audited": 0, "authorized_valid": 0, "legacy_unscoped": 0, "invalid": 0}
    findings: list[dict[str, object]] = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ValueError("every observation must be a mapping")
        totals["rows_audited"] += 1
        auth_values = [row.get(field) for field in _REQUIRED if field != "source"]
        if all(value is None for value in auth_values):
            totals["legacy_unscoped"] += 1
            continue
        try:
            actual = row.get("authorization_fingerprint")
            expected = reconstruct_authorization_fingerprint(row)
            if actual != expected:
                raise ValueError("authorization fingerprint does not match reconstructed metadata")
            totals["authorized_valid"] += 1
        except (TypeError, ValueError) as exc:
            totals["invalid"] += 1
            findings.append({"row_index": index, "reason": str(exc)})
    # Legacy rows are not corrupt merely because the old schema never stored
    # rights metadata. They are nevertheless unverifiable: a read-only audit
    # cannot distinguish a genuinely pre-provenance row from a newer row whose
    # entire provenance block was removed. Never report that situation as clean.
    status = (
        "review_required"
        if totals["invalid"] or totals["legacy_unscoped"]
        else "clean"
    )
    return {
        "status": status,
        **totals,
        "legacy_provenance_unverifiable": totals["legacy_unscoped"] > 0,
        "findings": findings,
        "legal_rights_verified": False,
    }
