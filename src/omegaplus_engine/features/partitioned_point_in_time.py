"""Compose chronological split membership with target-specific point-in-time features."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json
import re

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.features.point_in_time_assembly import build_point_in_time_feature_assembly


_SPLITS = ("train", "validation", "test")
_HEX_SHA256 = re.compile(r"[0-9a-f]{64}")


def _utc(value: object, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _parse_utc(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    return _utc(parsed, field)


def _sha256(payload: Mapping[str, object]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_partitioned_point_in_time_features(
    records: Sequence[CanonicalMatchV2],
    *,
    eligibility_manifest: Mapping[str, object],
    partition_manifest: Mapping[str, object],
    team_window: int = 5,
    competition_window: int = 50,
) -> dict[str, object]:
    """Assemble chronological split targets without pooling their feature cutoffs.

    Every target is passed independently through the point-in-time assembler.
    The full eligible history may be considered, but each source row must have
    kickoff and evidenced availability strictly before that target's kickoff.
    This supports chronological replay: an earlier validation/test result can
    enter a later target's history only after its evidenced availability time.
    """
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise ValueError("records must be a sequence of CanonicalMatchV2 rows")
    rows = list(records)
    if not rows or any(not isinstance(row, CanonicalMatchV2) for row in rows):
        raise ValueError("records must be a non-empty sequence of CanonicalMatchV2 rows")
    by_id = {row.match_id: row for row in rows}
    if len(by_id) != len(rows):
        raise ValueError("records contain duplicate match_id values")

    if not isinstance(eligibility_manifest, Mapping):
        raise ValueError("eligibility_manifest must be a mapping")
    if eligibility_manifest.get("manifest_schema") != "omegaplus-historical-eligibility-v1":
        raise ValueError("unsupported eligibility manifest schema")
    eligibility_fingerprint = eligibility_manifest.get("dataset_fingerprint")
    if not isinstance(eligibility_fingerprint, str) or _HEX_SHA256.fullmatch(eligibility_fingerprint) is None:
        raise ValueError("eligibility manifest has an invalid dataset fingerprint")
    entries = eligibility_manifest.get("entries")
    if not isinstance(entries, list):
        raise ValueError("eligibility manifest entries must be a list")
    entry_by_id: dict[str, Mapping[str, object]] = {}
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise ValueError("eligibility manifest entries must be mappings")
        mid = entry.get("match_id")
        if not isinstance(mid, str) or not mid or mid in entry_by_id:
            raise ValueError("eligibility manifest contains invalid or duplicate match IDs")
        entry_by_id[mid] = entry
    if set(entry_by_id) != set(by_id):
        raise ValueError("eligibility manifest must cover exactly the supplied records")

    if not isinstance(partition_manifest, Mapping):
        raise ValueError("partition_manifest must be a mapping")
    if partition_manifest.get("partition_schema") != "omegaplus-chronological-partitions-v1":
        raise ValueError("unsupported chronological partition schema")
    if partition_manifest.get("eligibility_dataset_fingerprint") != eligibility_fingerprint:
        raise ValueError("partition manifest does not reference the supplied eligibility manifest")
    partition_fingerprint = partition_manifest.get("partition_fingerprint")
    if not isinstance(partition_fingerprint, str) or _HEX_SHA256.fullmatch(partition_fingerprint) is None:
        raise ValueError("partition manifest has an invalid fingerprint")

    validation_start = _parse_utc(partition_manifest.get("validation_start_utc"), "validation_start_utc")
    test_start = _parse_utc(partition_manifest.get("test_start_utc"), "test_start_utc")
    test_end = _parse_utc(partition_manifest.get("test_end_utc"), "test_end_utc")
    if not validation_start < test_start < test_end:
        raise ValueError("partition boundaries must satisfy validation_start < test_start < test_end")

    raw_partitions = partition_manifest.get("partitions")
    if not isinstance(raw_partitions, Mapping) or set(raw_partitions) != set(_SPLITS):
        raise ValueError("partition manifest must contain exactly train, validation, and test")
    normalized_partitions: dict[str, list[dict[str, str]]] = {}
    assignments: list[dict[str, str]] = []
    seen: set[str] = set()
    for split in _SPLITS:
        raw_items = raw_partitions[split]
        if not isinstance(raw_items, list):
            raise ValueError(f"{split} partition must be a list")
        normalized: list[dict[str, str]] = []
        for item in raw_items:
            if not isinstance(item, Mapping):
                raise ValueError(f"{split} partition entries must be mappings")
            mid = item.get("match_id")
            if not isinstance(mid, str) or mid not in by_id:
                raise ValueError(f"{split} partition contains an unknown match ID")
            if mid in seen:
                raise ValueError(f"match {mid} appears in more than one partition")
            seen.add(mid)
            kickoff_text = item.get("kickoff_utc")
            kickoff = _parse_utc(kickoff_text, f"{split}[{mid}].kickoff_utc")
            record = by_id[mid]
            if record.date_precision != "timestamp" or record.kickoff_utc is None:
                raise ValueError(f"partition target {mid} lacks timestamp-precision kickoff")
            if kickoff != _utc(record.kickoff_utc, f"record kickoff[{mid}]"):
                raise ValueError(f"partition kickoff does not match canonical record for {mid}")
            expected_split = (
                "train" if kickoff < validation_start else
                "validation" if kickoff < test_start else
                "test" if kickoff < test_end else None
            )
            if expected_split != split:
                raise ValueError(f"partition membership for {mid} conflicts with chronological boundaries")
            entry = entry_by_id[mid]
            if entry.get("eligible_for_point_in_time_feature_history") is not True:
                raise ValueError(f"ineligible match {mid} cannot be a partition target")
            if not isinstance(entry.get("home_team_id"), str) or not isinstance(entry.get("away_team_id"), str):
                raise ValueError(f"partition target {mid} has unresolved team identities")
            normalized.append({"match_id": mid, "kickoff_utc": kickoff_text})
            assignments.append({"match_id": mid, "partition": split})
        expected_order = sorted(normalized, key=lambda item: (item["kickoff_utc"], item["match_id"]))
        if normalized != expected_order:
            raise ValueError(f"{split} partition entries are not in deterministic kickoff order")
        normalized_partitions[split] = normalized

    raw_excluded = partition_manifest.get("excluded")
    if not isinstance(raw_excluded, list) or any(not isinstance(item, Mapping) for item in raw_excluded):
        raise ValueError("partition exclusions must be a list of mappings")
    excluded = [dict(item) for item in raw_excluded]
    excluded_ids = [item.get("match_id") for item in excluded]
    if any(not isinstance(mid, str) or mid not in by_id for mid in excluded_ids):
        raise ValueError("partition exclusions contain an unknown match ID")
    if len(excluded_ids) != len(set(excluded_ids)) or seen.intersection(excluded_ids):
        raise ValueError("partition targets and exclusions must be disjoint and unique")
    if seen.union(excluded_ids) != set(by_id):
        raise ValueError("partition manifest must account for every canonical record")
    if excluded != sorted(excluded, key=lambda item: str(item.get("match_id"))):
        raise ValueError("partition exclusions are not in deterministic match-ID order")

    assignments.sort(key=lambda item: item["match_id"])
    expected_counts = {split: len(normalized_partitions[split]) for split in _SPLITS}
    if partition_manifest.get("counts") != expected_counts:
        raise ValueError("partition counts do not match partition membership")
    if partition_manifest.get("excluded_count") != len(excluded):
        raise ValueError("partition excluded_count does not match exclusions")
    partition_payload = {
        "partition_schema": "omegaplus-chronological-partitions-v1",
        "eligibility_dataset_fingerprint": eligibility_fingerprint,
        "validation_start_utc": validation_start.isoformat().replace("+00:00", "Z"),
        "test_start_utc": test_start.isoformat().replace("+00:00", "Z"),
        "test_end_utc": test_end.isoformat().replace("+00:00", "Z"),
        "assignments": assignments,
        "excluded": excluded,
    }
    if _sha256(partition_payload) != partition_fingerprint:
        raise ValueError("partition fingerprint does not match its membership and exclusions")

    split_results: dict[str, dict[str, object]] = {}
    for split in _SPLITS:
        target_ids = [item["match_id"] for item in normalized_partitions[split]]
        if target_ids:
            result = build_point_in_time_feature_assembly(
                rows,
                eligibility_manifest=eligibility_manifest,
                target_match_ids=target_ids,
                team_window=team_window,
                competition_window=competition_window,
            )
            feature_rows = result["feature_rows"]
            assembly_fingerprint = str(result["assembly_fingerprint"])
        else:
            feature_rows = []
            assembly_fingerprint = _sha256({
                "assembly_schema": "omegaplus-point-in-time-feature-assembly-v1",
                "eligibility_dataset_fingerprint": eligibility_fingerprint,
                "target_match_ids": [],
                "team_window": team_window,
                "competition_window": competition_window,
                "feature_rows": [],
            })
        split_results[split] = {
            "target_count": len(target_ids),
            "assembly_fingerprint": assembly_fingerprint,
            "feature_rows": feature_rows,
        }

    combined_payload = {
        "assembly_schema": "omegaplus-partitioned-point-in-time-features-v1",
        "eligibility_dataset_fingerprint": eligibility_fingerprint,
        "partition_fingerprint": partition_fingerprint,
        "team_window": team_window,
        "competition_window": competition_window,
        "splits": split_results,
    }
    return {
        "assembly_schema": "omegaplus-partitioned-point-in-time-features-v1",
        "assembly_fingerprint": _sha256(combined_payload),
        "eligibility_dataset_fingerprint": eligibility_fingerprint,
        "partition_fingerprint": partition_fingerprint,
        "counts": {split: split_results[split]["target_count"] for split in _SPLITS},
        "splits": split_results,
        "training_examples_built": False,
        "model_training_authorized": False,
        "production_ready": False,
        "evaluation_policy": (
            "Chronological replay: for each target, only eligible observations with kickoff "
            "and evidenced availability strictly before that target kickoff can contribute. "
            "An earlier validation/test match may contribute to a later target only after "
            "its evidenced availability time."
        ),
    }
