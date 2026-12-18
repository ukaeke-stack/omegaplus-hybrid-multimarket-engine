"""Portable export and offline verification for evidence checkpoint chains.

A bundle preserves the registry's records for independent transport and
verification. Its digest and local hash chain do not authenticate its producer
or prove when it was created.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timezone
import hashlib
import json
import re

from .forecast_evidence_report_validation import validate_forecast_evidence_report
from .sqlite_evidence_checkpoints import SQLiteEvidenceCheckpointRegistry


_BUNDLE_FIELDS = {"schema_version", "checkpoints", "bundle_sha256"}
_ENTRY_FIELDS = {
    "sequence", "checkpoint_id", "report_sha256", "report_json",
    "recorded_at_utc", "previous_hash", "checkpoint_hash",
}
_HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class EvidenceCheckpointBundleValidation:
    valid: bool
    errors: tuple[str, ...]
    checkpoint_count: int = 0
    bundle_sha256: str | None = None


def _reject_constant(value: str):
    raise ValueError(f"non-standard JSON constant: {value}")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _canonical(payload: dict) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _digest(payload: dict) -> str:
    return "sha256:" + hashlib.sha256(_canonical(payload)).hexdigest()


def _checkpoint_hash(entry: dict) -> str:
    payload = {
        "sequence": entry["sequence"],
        "checkpoint_id": entry["checkpoint_id"],
        "report_sha256": entry["report_sha256"],
        "recorded_at_utc": entry["recorded_at_utc"],
        "previous_hash": entry["previous_hash"],
    }
    return _digest(payload)


def export_evidence_checkpoint_bundle(
    registry: SQLiteEvidenceCheckpointRegistry,
) -> str:
    """Export a verified registry as deterministic, compact JSON."""
    entries = registry.load()
    checkpoints = []
    for entry in entries:
        timestamp = entry.recorded_at_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        checkpoints.append({
            "sequence": entry.sequence,
            "checkpoint_id": entry.checkpoint_id,
            "report_sha256": entry.report_sha256,
            "report_json": entry.report_json,
            "recorded_at_utc": timestamp,
            "previous_hash": entry.previous_hash,
            "checkpoint_hash": entry.checkpoint_hash,
        })
    payload = {"schema_version": 1, "checkpoints": checkpoints}
    return json.dumps(
        {**payload, "bundle_sha256": _digest(payload)},
        sort_keys=True, separators=(",", ":"), allow_nan=False,
    )


def validate_evidence_checkpoint_bundle(
    bundle_json: str,
) -> EvidenceCheckpointBundleValidation:
    """Validate a transported bundle without accessing the source registry."""
    if not isinstance(bundle_json, str):
        raise TypeError("bundle_json must be a string")
    try:
        data = json.loads(
            bundle_json,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        return EvidenceCheckpointBundleValidation(False, (f"invalid_json: {exc}",))
    if not isinstance(data, dict):
        return EvidenceCheckpointBundleValidation(False, ("bundle must be a JSON object",))
    if set(data) != _BUNDLE_FIELDS:
        missing = sorted(_BUNDLE_FIELDS - data.keys())
        extra = sorted(data.keys() - _BUNDLE_FIELDS)
        errors = []
        if missing:
            errors.append("missing_fields: " + ",".join(missing))
        if extra:
            errors.append("unexpected_fields: " + ",".join(extra))
        return EvidenceCheckpointBundleValidation(False, tuple(errors))
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        return EvidenceCheckpointBundleValidation(False, ("schema_version must be integer 1",))
    entries = data["checkpoints"]
    if not isinstance(entries, list):
        return EvidenceCheckpointBundleValidation(False, ("checkpoints must be an array",))

    errors: list[str] = []
    previous_hash = "genesis"
    seen_ids: set[str] = set()
    for expected_sequence, entry in enumerate(entries, start=1):
        prefix = f"checkpoint[{expected_sequence}]"
        if not isinstance(entry, dict) or set(entry) != _ENTRY_FIELDS:
            errors.append(f"{prefix}: invalid fields")
            continue
        if type(entry["sequence"]) is not int or entry["sequence"] != expected_sequence:
            errors.append(f"{prefix}: invalid sequence")
        checkpoint_id = entry["checkpoint_id"]
        if not isinstance(checkpoint_id, str) or not checkpoint_id.strip() or checkpoint_id in seen_ids:
            errors.append(f"{prefix}: invalid or duplicate checkpoint_id")
        else:
            seen_ids.add(checkpoint_id)
        if not isinstance(entry["report_json"], str):
            errors.append(f"{prefix}: report_json must be a string")
        else:
            report_validation = validate_forecast_evidence_report(entry["report_json"])
            if not report_validation.valid:
                errors.append(f"{prefix}: invalid embedded report")
            else:
                try:
                    report = json.loads(entry["report_json"])
                    if report["report_sha256"] != entry["report_sha256"]:
                        errors.append(f"{prefix}: report digest reference mismatch")
                except (ValueError, TypeError):
                    errors.append(f"{prefix}: invalid embedded report")
        for field in ("report_sha256", "checkpoint_hash"):
            if not isinstance(entry[field], str) or not _HASH_RE.fullmatch(entry[field]):
                errors.append(f"{prefix}: {field} is invalid")
        timestamp = entry["recorded_at_utc"]
        if not isinstance(timestamp, str):
            errors.append(f"{prefix}: recorded_at_utc must be a string")
        else:
            try:
                from datetime import datetime
                parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                canonical_timestamp = parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
                if parsed.tzinfo is None or timestamp != canonical_timestamp:
                    errors.append(f"{prefix}: timestamp must be canonical UTC")
            except ValueError:
                errors.append(f"{prefix}: invalid timestamp")
        if entry["previous_hash"] != previous_hash:
            errors.append(f"{prefix}: previous_hash link mismatch")
        if all(isinstance(entry[field], str) for field in ("checkpoint_id", "report_sha256", "recorded_at_utc", "previous_hash")) and type(entry["sequence"]) is int:
            try:
                if entry["checkpoint_hash"] != _checkpoint_hash(entry):
                    errors.append(f"{prefix}: checkpoint hash mismatch")
            except (TypeError, ValueError):
                errors.append(f"{prefix}: checkpoint hash cannot be computed")
        if isinstance(entry["checkpoint_hash"], str) and _HASH_RE.fullmatch(entry["checkpoint_hash"]):
            previous_hash = entry["checkpoint_hash"]

    supplied_digest = data["bundle_sha256"]
    payload = {"schema_version": data["schema_version"], "checkpoints": entries}
    expected_digest = _digest(payload)
    if not isinstance(supplied_digest, str) or not _HASH_RE.fullmatch(supplied_digest):
        errors.append("bundle_sha256 is invalid")
    elif supplied_digest != expected_digest:
        errors.append("bundle digest mismatch")
    return EvidenceCheckpointBundleValidation(
        not errors, tuple(errors), len(entries), expected_digest
    )
