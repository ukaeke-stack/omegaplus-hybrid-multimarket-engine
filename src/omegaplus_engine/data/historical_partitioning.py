"""Chronological, match-level partitioning for eligible historical records.

This creates split membership only. It does not construct model features,
labels, or authorize training.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json
import re

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def build_chronological_historical_partitions(
    records: Sequence[CanonicalMatchV2],
    *,
    eligibility_manifest: Mapping[str, object],
    validation_start: datetime,
    test_start: datetime,
    test_end: datetime,
) -> dict[str, object]:
    """Partition eligible matches into train, validation, and test time windows.

    Windows are half-open: train is before validation_start, validation is
    [validation_start, test_start), and test is [test_start, test_end).
    Matches sharing a kickoff timestamp always receive the same partition.
    The supplied eligibility manifest must describe exactly these records.
    """
    validation_at = _utc(validation_start, "validation_start")
    test_at = _utc(test_start, "test_start")
    end_at = _utc(test_end, "test_end")
    if not validation_at < test_at < end_at:
        raise ValueError("partition boundaries must satisfy validation_start < test_start < test_end")

    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise ValueError("records must be a sequence of CanonicalMatchV2 rows")
    rows = list(records)
    if any(not isinstance(row, CanonicalMatchV2) for row in rows):
        raise ValueError("records must contain only CanonicalMatchV2 rows")
    if not rows:
        raise ValueError("records must not be empty")
    record_by_id = {row.match_id: row for row in rows}
    if len(record_by_id) != len(rows):
        raise ValueError("records contain duplicate match_id values")

    if not isinstance(eligibility_manifest, Mapping):
        raise ValueError("eligibility_manifest must be a mapping")
    if eligibility_manifest.get("manifest_schema") != "omegaplus-historical-eligibility-v1":
        raise ValueError("unsupported historical eligibility manifest schema")
    parent_fingerprint = eligibility_manifest.get("dataset_fingerprint")
    if not isinstance(parent_fingerprint, str) or re.fullmatch(r"[0-9a-f]{64}", parent_fingerprint) is None:
        raise ValueError("eligibility manifest has an invalid dataset fingerprint")
    raw_entries = eligibility_manifest.get("entries")
    if not isinstance(raw_entries, list):
        raise ValueError("eligibility manifest entries must be a list")

    entry_by_id: dict[str, Mapping[str, object]] = {}
    for entry in raw_entries:
        if not isinstance(entry, Mapping):
            raise ValueError("eligibility manifest entries must be mappings")
        match_id = entry.get("match_id")
        if not isinstance(match_id, str) or not match_id:
            raise ValueError("eligibility manifest entry has an invalid match_id")
        if match_id in entry_by_id:
            raise ValueError("eligibility manifest contains duplicate match_id values")
        entry_by_id[match_id] = entry
    if set(entry_by_id) != set(record_by_id):
        raise ValueError("eligibility manifest must cover exactly the supplied records")

    partitions: dict[str, list[dict[str, str]]] = {
        "train": [], "validation": [], "test": [],
    }
    excluded: list[dict[str, object]] = []
    assignments: list[dict[str, str]] = []
    for row in sorted(rows, key=lambda item: (item.kickoff_utc or datetime.min.replace(tzinfo=timezone.utc), item.match_id)):
        entry = entry_by_id[row.match_id]
        eligible = entry.get("eligible_for_point_in_time_feature_history")
        if not isinstance(eligible, bool):
            raise ValueError(f"eligibility entry for {row.match_id} has no boolean decision")
        reasons = entry.get("exclusion_reasons", [])
        if not isinstance(reasons, list) or any(not isinstance(reason, str) for reason in reasons):
            raise ValueError(f"eligibility entry for {row.match_id} has invalid exclusion reasons")
        if not eligible:
            excluded.append({
                "match_id": row.match_id,
                "reason": "historical_feature_history_ineligible",
                "eligibility_exclusion_reasons": sorted(set(reasons)),
            })
            continue
        if row.date_precision != "timestamp" or row.kickoff_utc is None:
            raise ValueError(f"eligible record {row.match_id} lacks timestamp-precision kickoff")
        kickoff = _utc(row.kickoff_utc, f"kickoff_utc[{row.match_id}]")
        if kickoff < validation_at:
            split = "train"
        elif kickoff < test_at:
            split = "validation"
        elif kickoff < end_at:
            split = "test"
        else:
            excluded.append({
                "match_id": row.match_id,
                "reason": "outside_partition_time_window",
                "eligibility_exclusion_reasons": [],
            })
            continue
        item = {
            "match_id": row.match_id,
            "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
        }
        partitions[split].append(item)
        assignments.append({"match_id": row.match_id, "partition": split})

    for values in partitions.values():
        values.sort(key=lambda item: (item["kickoff_utc"], item["match_id"]))
    excluded.sort(key=lambda item: str(item["match_id"]))
    assignments.sort(key=lambda item: item["match_id"])

    competition_counts: dict[str, dict[str, int]] = {}
    season_counts: dict[str, dict[str, int]] = {}
    for split, items in partitions.items():
        competition_counter = Counter(record_by_id[item["match_id"]].competition_id for item in items)
        season_counter = Counter(record_by_id[item["match_id"]].season for item in items)
        competition_counts[split] = dict(sorted(competition_counter.items()))
        season_counts[split] = dict(sorted(season_counter.items()))

    fingerprint_payload = {
        "partition_schema": "omegaplus-chronological-partitions-v1",
        "eligibility_dataset_fingerprint": parent_fingerprint,
        "validation_start_utc": validation_at.isoformat().replace("+00:00", "Z"),
        "test_start_utc": test_at.isoformat().replace("+00:00", "Z"),
        "test_end_utc": end_at.isoformat().replace("+00:00", "Z"),
        "assignments": assignments,
        "excluded": excluded,
    }
    encoded = json.dumps(
        fingerprint_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return {
        "partition_schema": "omegaplus-chronological-partitions-v1",
        "partition_fingerprint": hashlib.sha256(encoded).hexdigest(),
        "eligibility_dataset_fingerprint": parent_fingerprint,
        "validation_start_utc": validation_at.isoformat().replace("+00:00", "Z"),
        "test_start_utc": test_at.isoformat().replace("+00:00", "Z"),
        "test_end_utc": end_at.isoformat().replace("+00:00", "Z"),
        "counts": {name: len(items) for name, items in partitions.items()},
        "excluded_count": len(excluded),
        "partitions": partitions,
        "excluded": excluded,
        "competition_counts": competition_counts,
        "season_counts": season_counts,
        "training_examples_built": False,
        "model_training_authorized": False,
        "limitations": [
            "This manifest assigns match-level split membership only.",
            "Features for each target must be regenerated using only observations available before that target kickoff.",
            "Target outcomes must not be included in their own feature vectors.",
            "This does not independently verify source rights or authorize model training.",
        ],
    }
