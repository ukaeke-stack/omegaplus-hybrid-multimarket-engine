"""Validate split-safe feature/label correspondence without materializing training rows."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json
import re

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2


_SPLITS = ("train", "validation", "test")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_LABEL_SCHEMA = "omegaplus-separate-historical-labels-v1"
_FEATURE_SCHEMA = "omegaplus-partitioned-point-in-time-features-v1"
_PARTITION_SCHEMA = "omegaplus-chronological-partitions-v1"


def _hash(payload: Mapping[str, object]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return _utc(value, "timestamp").isoformat().replace("+00:00", "Z")


def _require_hash(value: object, field: str) -> str:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise ValueError(f"{field} must be a lowercase SHA-256 fingerprint")
    return value


def _verify_partition_manifest(
    partition_manifest: Mapping[str, object],
    records_by_id: Mapping[str, CanonicalMatchV2],
    eligibility_fingerprint: str,
) -> dict[str, list[str]]:
    if partition_manifest.get("partition_schema") != _PARTITION_SCHEMA:
        raise ValueError("unsupported chronological partition manifest schema")
    if partition_manifest.get("eligibility_dataset_fingerprint") != eligibility_fingerprint:
        raise ValueError("partition and feature eligibility fingerprints differ")
    partition_fp = _require_hash(partition_manifest.get("partition_fingerprint"), "partition_fingerprint")
    validation = _timestamp(partition_manifest.get("validation_start_utc"), "validation_start_utc")
    test_start = _timestamp(partition_manifest.get("test_start_utc"), "test_start_utc")
    test_end = _timestamp(partition_manifest.get("test_end_utc"), "test_end_utc")
    if not validation < test_start < test_end:
        raise ValueError("partition boundaries are not strictly chronological")
    raw = partition_manifest.get("partitions")
    if not isinstance(raw, Mapping) or set(raw) != set(_SPLITS):
        raise ValueError("partition manifest must contain exactly train, validation, and test")
    assignments: list[dict[str, str]] = []
    ids_by_split: dict[str, list[str]] = {}
    seen: set[str] = set()
    for split in _SPLITS:
        items = raw[split]
        if not isinstance(items, list):
            raise ValueError(f"{split} partition must be a list")
        normalized: list[tuple[str, str]] = []
        for item in items:
            if not isinstance(item, Mapping):
                raise ValueError(f"{split} partition contains a malformed member")
            mid = item.get("match_id")
            if not isinstance(mid, str) or mid not in records_by_id or mid in seen:
                raise ValueError(f"{split} partition contains an unknown or duplicate target")
            seen.add(mid)
            kickoff = _timestamp(item.get("kickoff_utc"), f"{split}[{mid}].kickoff_utc")
            record = records_by_id[mid]
            if record.date_precision != "timestamp" or record.kickoff_utc is None:
                raise ValueError(f"partition target {mid} lacks a canonical kickoff")
            if kickoff != _utc(record.kickoff_utc, f"record kickoff[{mid}]"):
                raise ValueError(f"partition kickoff differs from canonical record {mid}")
            expected = "train" if kickoff < validation else "validation" if kickoff < test_start else "test" if kickoff < test_end else None
            if expected != split:
                raise ValueError(f"partition membership for {mid} conflicts with its time boundaries")
            normalized.append((mid, _iso(kickoff)))
            assignments.append({"match_id": mid, "partition": split})
        if normalized != sorted(normalized, key=lambda pair: (pair[1], pair[0])):
            raise ValueError(f"{split} partition membership is not deterministically ordered")
        ids_by_split[split] = [mid for mid, _ in normalized]

    excluded = partition_manifest.get("excluded")
    if not isinstance(excluded, list) or any(not isinstance(item, Mapping) for item in excluded):
        raise ValueError("partition exclusions must be a list of mappings")
    excluded_ids = [item.get("match_id") for item in excluded]
    if any(not isinstance(mid, str) or mid not in records_by_id for mid in excluded_ids):
        raise ValueError("partition exclusions contain an unknown match")
    if len(excluded_ids) != len(set(excluded_ids)) or seen.intersection(excluded_ids):
        raise ValueError("partition members and exclusions must be disjoint and unique")
    if seen.union(excluded_ids) != set(records_by_id):
        raise ValueError("partition manifest does not account for every canonical record")
    if excluded != sorted(excluded, key=lambda item: str(item.get("match_id"))):
        raise ValueError("partition exclusions are not deterministically ordered")
    assignments.sort(key=lambda item: item["match_id"])
    counts = {split: len(ids_by_split[split]) for split in _SPLITS}
    if partition_manifest.get("counts") != counts:
        raise ValueError("partition counts do not match membership")
    if partition_manifest.get("excluded_count") != len(excluded):
        raise ValueError("partition excluded_count does not match exclusions")
    payload = {
        "partition_schema": _PARTITION_SCHEMA,
        "eligibility_dataset_fingerprint": eligibility_fingerprint,
        "validation_start_utc": _iso(validation),
        "test_start_utc": _iso(test_start),
        "test_end_utc": _iso(test_end),
        "assignments": assignments,
        "excluded": [dict(item) for item in excluded],
    }
    if _hash(payload) != partition_fp:
        raise ValueError("partition fingerprint does not match membership and exclusions")
    return ids_by_split


def validate_feature_label_alignment(
    records: Sequence[CanonicalMatchV2],
    *,
    eligibility_manifest: Mapping[str, object],
    partition_manifest: Mapping[str, object],
    partitioned_features: Mapping[str, object],
    label_artifact: Mapping[str, object],
    market_id: str,
) -> dict[str, object]:
    """Fail closed unless features, labels, canonical targets and splits align.

    The result is an alignment report containing identifiers and counts only.
    It deliberately does not join feature values and outcomes or create a
    training matrix.
    """
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise ValueError("records must be a sequence of canonical matches")
    rows = list(records)
    if any(not isinstance(row, CanonicalMatchV2) for row in rows):
        raise ValueError("records must contain only CanonicalMatchV2 rows")
    by_id = {row.match_id: row for row in rows}
    if not rows or len(by_id) != len(rows):
        raise ValueError("records must be non-empty with unique match IDs")

    if not isinstance(eligibility_manifest, Mapping) or eligibility_manifest.get("manifest_schema") != "omegaplus-historical-eligibility-v1":
        raise ValueError("unsupported historical eligibility manifest")
    eligibility_fp = _require_hash(eligibility_manifest.get("dataset_fingerprint"), "eligibility dataset fingerprint")
    entries = eligibility_manifest.get("entries")
    if not isinstance(entries, list):
        raise ValueError("eligibility manifest entries must be a list")
    entry_by_id: dict[str, Mapping[str, object]] = {}
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise ValueError("eligibility entries must be mappings")
        mid = entry.get("match_id")
        if not isinstance(mid, str) or mid in entry_by_id:
            raise ValueError("eligibility manifest contains duplicate or invalid match IDs")
        entry_by_id[mid] = entry
    if set(entry_by_id) != set(by_id):
        raise ValueError("eligibility manifest must cover exactly the canonical records")

    partition_ids = _verify_partition_manifest(partition_manifest, by_id, eligibility_fp)
    if not isinstance(partitioned_features, Mapping) or partitioned_features.get("assembly_schema") != _FEATURE_SCHEMA:
        raise ValueError("unsupported partitioned feature artifact")
    feature_fp = _require_hash(partitioned_features.get("assembly_fingerprint"), "feature assembly fingerprint")
    if partitioned_features.get("partition_fingerprint") != partition_manifest.get("partition_fingerprint"):
        raise ValueError("feature artifact references a different partition manifest")
    if partitioned_features.get("eligibility_dataset_fingerprint") != eligibility_fp:
        raise ValueError("feature artifact references a different eligibility manifest")
    feature_splits = partitioned_features.get("splits")
    if not isinstance(feature_splits, Mapping) or set(feature_splits) != set(_SPLITS):
        raise ValueError("feature artifact must contain exactly train, validation, and test")

    if not isinstance(label_artifact, Mapping) or label_artifact.get("label_schema") != _LABEL_SCHEMA:
        raise ValueError("unsupported separate label artifact")
    if label_artifact.get("market_id") != market_id:
        raise ValueError("label artifact market does not match requested market")
    if market_id != "over_2_5":
        raise ValueError("only the Over 2.5 label alignment contract is implemented")
    label_fp = _require_hash(label_artifact.get("label_fingerprint"), "label fingerprint")
    if label_artifact.get("feature_assembly_fingerprint") != feature_fp:
        raise ValueError("labels were generated from a different feature assembly")
    if label_artifact.get("partition_fingerprint") != partition_manifest.get("partition_fingerprint"):
        raise ValueError("labels reference a different chronological partition")
    if label_artifact.get("eligibility_dataset_fingerprint") != eligibility_fp:
        raise ValueError("labels reference a different eligibility manifest")
    cutoff = _timestamp(label_artifact.get("label_cutoff_utc"), "label_cutoff_utc")

    labels_by_split = label_artifact.get("labels_by_split")
    exclusions_by_split = label_artifact.get("exclusions_by_split")
    counts = label_artifact.get("counts")
    if not isinstance(labels_by_split, Mapping) or set(labels_by_split) != set(_SPLITS):
        raise ValueError("label artifact must contain exactly three split maps")
    if not isinstance(exclusions_by_split, Mapping) or set(exclusions_by_split) != set(_SPLITS):
        raise ValueError("label exclusions must contain exactly three split lists")
    if not isinstance(counts, Mapping):
        raise ValueError("label counts must be a mapping")
    fingerprint_payload = {
        "label_schema": _LABEL_SCHEMA,
        "market_id": market_id,
        "label_cutoff_utc": _iso(cutoff),
        "feature_assembly_fingerprint": feature_fp,
        "partition_fingerprint": partition_manifest["partition_fingerprint"],
        "eligibility_dataset_fingerprint": eligibility_fp,
        "labels_by_split": labels_by_split,
        "exclusions_by_split": exclusions_by_split,
    }
    if _hash(fingerprint_payload) != label_fp:
        raise ValueError("label fingerprint does not match label content")

    aligned: dict[str, list[str]] = {}
    label_counts: dict[str, int] = {}
    for split in _SPLITS:
        block = feature_splits[split]
        if not isinstance(block, Mapping):
            raise ValueError(f"{split} feature split must be a mapping")
        feature_rows = block.get("feature_rows")
        if not isinstance(feature_rows, list) or block.get("target_count") != len(feature_rows):
            raise ValueError(f"{split} feature rows and target_count disagree")
        feature_ids: list[str] = []
        for feature_row in feature_rows:
            if not isinstance(feature_row, Mapping):
                raise ValueError(f"{split} contains a malformed feature row")
            mid = feature_row.get("target_match_id")
            if not isinstance(mid, str) or mid not in by_id or mid in feature_ids:
                raise ValueError(f"{split} contains an unknown or duplicate feature target")
            feature_ids.append(mid)
            record = by_id[mid]
            if record.date_precision != "timestamp" or record.kickoff_utc is None:
                raise ValueError(f"feature target {mid} has no canonical kickoff")
            if _timestamp(feature_row.get("target_kickoff_utc"), f"feature target kickoff[{mid}]") != _utc(record.kickoff_utc, f"canonical kickoff[{mid}]"):
                raise ValueError(f"feature target kickoff mismatch for {mid}")
            entry = entry_by_id[mid]
            if entry.get("eligible_for_point_in_time_feature_history") is not True:
                raise ValueError(f"feature target {mid} is not eligible")
            if feature_row.get("competition_id") != record.competition_id:
                raise ValueError(f"feature target competition mismatch for {mid}")
            if feature_row.get("home_team_id") != entry.get("home_team_id") or feature_row.get("away_team_id") != entry.get("away_team_id"):
                raise ValueError(f"feature target team identity mismatch for {mid}")
        if feature_ids != partition_ids[split]:
            raise ValueError(f"{split} feature targets do not exactly match partition membership/order")

        labels = labels_by_split[split]
        exclusions = exclusions_by_split[split]
        if not isinstance(labels, Mapping) or not isinstance(exclusions, list):
            raise ValueError(f"{split} labels/exclusions have invalid structure")
        if counts.get(split) != len(labels):
            raise ValueError(f"{split} label count does not match label membership")
        excluded_ids: list[str] = []
        for exclusion in exclusions:
            if not isinstance(exclusion, Mapping) or not isinstance(exclusion.get("match_id"), str):
                raise ValueError(f"{split} contains malformed label exclusion")
            excluded_ids.append(exclusion["match_id"])
        if len(excluded_ids) != len(set(excluded_ids)):
            raise ValueError(f"{split} contains duplicate label exclusions")
        if set(labels).intersection(excluded_ids) or set(labels).union(excluded_ids) != set(feature_ids):
            raise ValueError(f"{split} labels and exclusions do not account for every feature target")
        for mid, label in labels.items():
            if not isinstance(label, Mapping) or label.get("target_match_id") != mid:
                raise ValueError(f"{split} label key and target ID differ")
            if label.get("market_id") != market_id or label.get("label_schema") != "historical-outcome-label-v1":
                raise ValueError(f"{split} label has unsupported market/schema")
            if label.get("result_status") != "final":
                raise ValueError(f"{split} label {mid} is not confirmed final")
            if label.get("outcome") not in {"over", "under"}:
                raise ValueError(f"{split} label has an invalid Over 2.5 outcome")
            available = _timestamp(label.get("available_at_utc"), f"label availability[{mid}]")
            if available < _utc(by_id[mid].kickoff_utc, f"kickoff[{mid}]") or available >= cutoff:
                raise ValueError(f"{split} label availability is outside its allowed interval for {mid}")
            for field in ("availability_evidence_ref", "label_source_id", "label_source_url", "label_licence_reference"):
                value = label.get(field)
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"{split} label {mid} lacks {field}")
            if mid not in label_artifact.get("labels_by_split", {}).get(split, {}):
                raise ValueError(f"label target {mid} is not in its declared split")
        aligned[split] = sorted(labels)
        label_counts[split] = len(labels)

    all_feature_ids = {mid for ids in partition_ids.values() for mid in ids}
    if set().union(*(set(aligned[split]) for split in _SPLITS)).difference(all_feature_ids):
        raise ValueError("label target is not a partitioned feature target")
    return {
        "alignment_schema": "omegaplus-feature-label-alignment-v1",
        "alignment_fingerprint": _hash({
            "feature_assembly_fingerprint": feature_fp,
            "label_fingerprint": label_fp,
            "partition_fingerprint": partition_manifest["partition_fingerprint"],
            "eligibility_dataset_fingerprint": eligibility_fp,
            "market_id": market_id,
            "aligned_target_ids_by_split": aligned,
        }),
        "market_id": market_id,
        "feature_assembly_fingerprint": feature_fp,
        "label_fingerprint": label_fp,
        "partition_fingerprint": partition_manifest["partition_fingerprint"],
        "eligibility_dataset_fingerprint": eligibility_fp,
        "feature_counts": {split: len(partition_ids[split]) for split in _SPLITS},
        "label_counts": label_counts,
        "aligned_target_ids_by_split": aligned,
        "alignment_complete": all(len(aligned[split]) == len(partition_ids[split]) for split in _SPLITS),
        "feature_label_values_joined": False,
        "training_examples_materialized": False,
        "model_training_authorized": False,
        "production_ready": False,
    }
