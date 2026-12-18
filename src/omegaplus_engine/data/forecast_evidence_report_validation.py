"""Strict validation of exported MODEL-39 forecast-evidence reports.

This verifies report structure and its self-contained digest only. It does not
authenticate the producer or anchor the report to an external trusted source.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re


_REQUIRED_FIELDS = {
    "schema_version",
    "verified",
    "audit_event_count",
    "trace_count",
    "audit_head_hash",
    "trace_head_hash",
    "unresolved_audit_event_ids",
    "report_sha256",
}
_HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class ForecastEvidenceReportValidation:
    valid: bool
    errors: tuple[str, ...]


def _reject_constant(value: str):
    raise ValueError(f"non-standard JSON constant: {value}")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def validate_forecast_evidence_report(report_json: str) -> ForecastEvidenceReportValidation:
    """Validate schema, semantic invariants, canonical digest and JSON strictness."""
    if not isinstance(report_json, str):
        raise TypeError("report_json must be a string")
    errors: list[str] = []
    try:
        data = json.loads(
            report_json,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        return ForecastEvidenceReportValidation(False, (f"invalid_json: {exc}",))

    if not isinstance(data, dict):
        return ForecastEvidenceReportValidation(False, ("report must be a JSON object",))
    missing = sorted(_REQUIRED_FIELDS - data.keys())
    extra = sorted(data.keys() - _REQUIRED_FIELDS)
    if missing:
        errors.append("missing_fields: " + ",".join(missing))
    if extra:
        errors.append("unexpected_fields: " + ",".join(extra))
    if errors:
        return ForecastEvidenceReportValidation(False, tuple(errors))

    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        errors.append("schema_version must be integer 1")
    if type(data["verified"]) is not bool:
        errors.append("verified must be boolean")
    for field in ("audit_event_count", "trace_count"):
        if type(data[field]) is not int or data[field] < 0:
            errors.append(f"{field} must be a non-negative integer")
    for field in ("audit_head_hash", "trace_head_hash"):
        value = data[field]
        if not isinstance(value, str) or (value != "genesis" and not _HASH_RE.fullmatch(value)):
            errors.append(f"{field} must be genesis or a lowercase SHA-256 digest")

    unresolved = data["unresolved_audit_event_ids"]
    unresolved_is_valid = (
        isinstance(unresolved, list)
        and all(isinstance(item, str) and item.strip() for item in unresolved)
        and unresolved == sorted(set(unresolved))
    )
    if not unresolved_is_valid:
        errors.append("unresolved_audit_event_ids must be a sorted unique list of non-empty strings")
    elif type(data["verified"]) is bool and data["verified"] is not (len(unresolved) == 0):
        errors.append("verified must be true exactly when unresolved references are empty")

    for count_field, head_field in (
        ("audit_event_count", "audit_head_hash"),
        ("trace_count", "trace_head_hash"),
    ):
        count = data[count_field]
        head = data[head_field]
        if type(count) is int and count == 0 and head != "genesis":
            errors.append(f"{head_field} must be genesis when {count_field} is zero")
        elif type(count) is int and count > 0 and head == "genesis":
            errors.append(f"{head_field} cannot be genesis when {count_field} is positive")

    supplied_digest = data["report_sha256"]
    if not isinstance(supplied_digest, str) or not _HASH_RE.fullmatch(supplied_digest):
        errors.append("report_sha256 must be a lowercase SHA-256 digest")
    else:
        payload = {key: data[key] for key in sorted(_REQUIRED_FIELDS - {"report_sha256"})}
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        expected = "sha256:" + hashlib.sha256(encoded).hexdigest()
        if supplied_digest != expected:
            errors.append("report digest mismatch")

    return ForecastEvidenceReportValidation(not errors, tuple(errors))
