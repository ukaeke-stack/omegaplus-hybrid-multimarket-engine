"""Content-addressed provenance manifests for settled football datasets.

This module validates supplied records and fingerprints their canonical content.
It does not authenticate source providers, establish data-use rights, or prove
that a caller's provenance claims are true.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json
import math

_SCHEMA = "omegaplus-dataset-provenance-manifest-v1"
_ROW_FIELDS = {"fixture_id", "kickoff_at_utc", "settled_at_utc", "target", "source_reference"}
_META_FIELDS = {
    "dataset_id", "dataset_role", "source_name", "source_reference",
    "access_basis", "label_schema", "window_start_utc", "window_end_utc",
    "settlement_cutoff_utc", "created_at_utc",
}


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _timestamp(value, field):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _normalized_timestamp(value, field):
    return _timestamp(value, field).isoformat().replace("+00:00", "Z")


def _nonempty(value, field, maximum=500):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f"{field} must be a non-empty string of at most {maximum} characters")
    return value.strip()


def _validate_target(value):
    if value is None or isinstance(value, (dict, list)):
        raise ValueError("target must be a non-null JSON scalar")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("target must be finite")
    _canonical(value)
    return value


def build_dataset_manifest(metadata: Mapping, rows: Sequence[Mapping]) -> dict:
    """Validate settled rows and return a deterministic content-addressed manifest."""
    if not isinstance(metadata, Mapping) or set(metadata) != _META_FIELDS:
        raise ValueError("metadata does not match the exact manifest schema")
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
        raise ValueError("rows must be a non-empty sequence")

    meta = dict(metadata)
    for field in ("dataset_id", "source_name", "source_reference", "access_basis", "label_schema"):
        meta[field] = _nonempty(meta[field], field)
    if not isinstance(meta["dataset_role"], str) or meta["dataset_role"] not in {"train", "holdout", "validation"}:
        raise ValueError("dataset_role must be train, validation, or holdout")

    window_start = _timestamp(meta["window_start_utc"], "window_start_utc")
    window_end = _timestamp(meta["window_end_utc"], "window_end_utc")
    cutoff = _timestamp(meta["settlement_cutoff_utc"], "settlement_cutoff_utc")
    created = _timestamp(meta["created_at_utc"], "created_at_utc")
    if window_start >= window_end:
        raise ValueError("dataset window must have positive duration")
    if cutoff < window_end:
        raise ValueError("settlement cutoff must not precede the dataset window end")
    if created < cutoff:
        raise ValueError("manifest creation must not precede settlement cutoff")

    normalized_rows = []
    seen = set()
    for index, raw in enumerate(rows):
        if not isinstance(raw, Mapping) or set(raw) != _ROW_FIELDS:
            raise ValueError(f"row {index} does not match the exact row schema")
        row = dict(raw)
        fixture_id = _nonempty(row["fixture_id"], f"rows[{index}].fixture_id")
        if fixture_id in seen:
            raise ValueError(f"duplicate fixture_id: {fixture_id}")
        seen.add(fixture_id)
        kickoff = _timestamp(row["kickoff_at_utc"], f"rows[{index}].kickoff_at_utc")
        settled = _timestamp(row["settled_at_utc"], f"rows[{index}].settled_at_utc")
        if not window_start <= kickoff < window_end:
            raise ValueError(f"row {fixture_id} kickoff falls outside dataset window")
        if settled < kickoff:
            raise ValueError(f"row {fixture_id} settled before kickoff")
        if settled > cutoff:
            raise ValueError(f"row {fixture_id} settled after settlement cutoff")
        normalized_rows.append({
            "fixture_id": fixture_id,
            "kickoff_at_utc": kickoff.isoformat().replace("+00:00", "Z"),
            "settled_at_utc": settled.isoformat().replace("+00:00", "Z"),
            "target": _validate_target(row["target"]),
            "source_reference": _nonempty(row["source_reference"], f"rows[{index}].source_reference"),
        })

    normalized_rows.sort(key=lambda item: item["fixture_id"])
    normalized_meta = {
        **meta,
        "window_start_utc": window_start.isoformat().replace("+00:00", "Z"),
        "window_end_utc": window_end.isoformat().replace("+00:00", "Z"),
        "settlement_cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
        "created_at_utc": created.isoformat().replace("+00:00", "Z"),
    }
    payload = {
        "schema": _SCHEMA,
        "metadata": normalized_meta,
        "row_count": len(normalized_rows),
        "rows": normalized_rows,
    }
    fingerprint = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    return {**payload, "manifest_fingerprint": fingerprint}


def verify_dataset_manifest(manifest: Mapping) -> bool:
    """Rebuild and verify a manifest's schema, ordering, counts, and fingerprint."""
    if not isinstance(manifest, Mapping):
        raise ValueError("manifest must be a mapping")
    data = dict(manifest)
    if set(data) != {"schema", "metadata", "row_count", "rows", "manifest_fingerprint"}:
        raise ValueError("manifest does not match the exact manifest schema")
    if data.get("schema") != _SCHEMA:
        raise ValueError("unsupported manifest schema")
    rebuilt = build_dataset_manifest(data.get("metadata"), data.get("rows"))
    if type(data.get("row_count")) is not int or data.get("row_count") != rebuilt["row_count"]:
        raise ValueError("manifest row_count mismatch")
    if data.get("manifest_fingerprint") != rebuilt["manifest_fingerprint"]:
        raise ValueError("manifest fingerprint mismatch")
    if data != rebuilt:
        raise ValueError("manifest is not in canonical normalized form")
    return True
