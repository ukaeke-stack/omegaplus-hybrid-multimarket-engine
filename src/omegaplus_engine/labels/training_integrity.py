"""Cross-split integrity and point-in-time leakage audits for training data."""
from __future__ import annotations
from collections.abc import Mapping
from datetime import datetime
import hashlib
import json
import math
from typing import Any

_SPLITS = ("train", "validation", "test")

def _time(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed

def _hash(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

def audit_training_dataset_integrity(dataset: Mapping[str, Any], *, maximum_cross_split_duplicate_feature_rate: float = 1.0) -> dict[str, Any]:
    """Fail closed on identity, chronology, or point-in-time provenance violations."""
    threshold = maximum_cross_split_duplicate_feature_rate
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(float(threshold)) or not 0 <= threshold <= 1:
        raise ValueError("maximum_cross_split_duplicate_feature_rate must be between zero and one")
    splits = dataset.get("splits")
    if not isinstance(splits, Mapping) or set(splits) != set(_SPLITS):
        raise ValueError("dataset must contain exactly train, validation, and test splits")

    all_ids: dict[str, str] = {}
    split_times: dict[str, list[datetime]] = {split: [] for split in _SPLITS}
    signatures: dict[str, set[str]] = {split: set() for split in _SPLITS}
    rows_total = feature_checked = labels_checked = 0
    violations: list[str] = []
    counts_by_split: dict[str, dict[str, int]] = {}

    for split in _SPLITS:
        rows = splits[split]
        if not isinstance(rows, list) or any(not isinstance(row, Mapping) for row in rows):
            raise ValueError(f"{split} must contain materialized example mappings")
        counts = {"feature_sources_checked": 0, "label_sources_checked": 0}
        for row in rows:
            rows_total += 1
            target = row.get("target_match_id")
            if not isinstance(target, str) or not target.strip():
                raise ValueError(f"{split} row has no target_match_id")
            if target in all_ids:
                violations.append(f"target_appears_in_multiple_splits:{target}:{all_ids[target]}:{split}")
            else:
                all_ids[target] = split
            kickoff = _time(row.get("target_kickoff_utc"), f"{split}.{target}.target_kickoff_utc")
            split_times[split].append(kickoff)
            features = row.get("features")
            if not isinstance(features, Mapping):
                raise ValueError(f"{split} row {target} has no feature mapping")
            signatures[split].add(_hash(features))

            provenance = row.get("feature_provenance")
            if not isinstance(provenance, Mapping) or not provenance:
                violations.append(f"missing_feature_provenance:{split}:{target}")
            else:
                for family, entries in provenance.items():
                    if not isinstance(entries, list):
                        violations.append(f"malformed_feature_provenance:{split}:{target}:{family}")
                        continue
                    seen: set[str] = set()
                    for entry in entries:
                        if not isinstance(entry, Mapping):
                            violations.append(f"malformed_feature_source:{split}:{target}:{family}")
                            continue
                        source = entry.get("match_id")
                        if not isinstance(source, str) or not source or source == target or source in seen:
                            violations.append(f"invalid_or_repeated_feature_source:{split}:{target}:{family}")
                            continue
                        seen.add(source)
                        available = _time(entry.get("available_at_utc"), f"{split}.{target}.{family}.available_at_utc")
                        if available >= kickoff:
                            violations.append(f"feature_source_not_available_before_kickoff:{split}:{target}:{source}")
                        for field in ("availability_evidence_ref", "source_id", "source_url", "licence_reference"):
                            if not isinstance(entry.get(field), str) or not entry[field].strip():
                                violations.append(f"missing_feature_source_{field}:{split}:{target}:{source}")
                        feature_checked += 1
                        counts["feature_sources_checked"] += 1

            if row.get("label") not in (0, 1):
                violations.append(f"invalid_binary_label:{split}:{target}")
            label = row.get("label_provenance")
            if not isinstance(label, Mapping):
                violations.append(f"missing_label_provenance:{split}:{target}")
            else:
                available = _time(label.get("available_at_utc"), f"{split}.{target}.label_available_at_utc")
                if available < kickoff:
                    violations.append(f"label_available_before_target_kickoff:{split}:{target}")
                if label.get("result_status") != "final":
                    violations.append(f"label_result_not_final:{split}:{target}")
                for field in ("availability_evidence_ref", "source_id", "source_url", "licence_reference"):
                    if not isinstance(label.get(field), str) or not label[field].strip():
                        violations.append(f"missing_label_source_{field}:{split}:{target}")
                labels_checked += 1
                counts["label_sources_checked"] += 1
        counts_by_split[split] = counts

    for earlier, later in (("train", "validation"), ("validation", "test")):
        if split_times[earlier] and split_times[later] and max(split_times[earlier]) >= min(split_times[later]):
            violations.append(f"chronological_partition_overlap:{earlier}:{later}")

    repeated: set[str] = set()
    for index, earlier in enumerate(_SPLITS):
        for later in _SPLITS[index + 1:]:
            repeated.update(signatures[earlier].intersection(signatures[later]))
    duplicate_rows = sum(1 for split in _SPLITS for row in splits[split] if _hash(row["features"]) in repeated)
    duplicate_rate = duplicate_rows / rows_total if rows_total else 0.0
    if duplicate_rate > threshold:
        violations.append("cross_split_exact_feature_duplicate_rate_exceeded")

    report = {
        "integrity_schema": "omegaplus-training-dataset-integrity-v1",
        "dataset_fingerprint": dataset.get("dataset_fingerprint"),
        "target_count": rows_total,
        "unique_target_count": len(all_ids),
        "split_target_counts": {split: len(splits[split]) for split in _SPLITS},
        "chronological_split_order_verified": not any(v.startswith("chronological_partition_overlap:") for v in violations),
        "cross_split_exact_feature_duplicate_rows": duplicate_rows,
        "cross_split_exact_feature_duplicate_rate": round(duplicate_rate, 8),
        "feature_provenance_entries_checked": feature_checked,
        "label_provenance_entries_checked": labels_checked,
        "provenance_checks_by_split": counts_by_split,
        "violations": sorted(set(violations)),
        "passed": not violations,
        "near_duplicate_detection": "not_performed_without_validated_distance_metric",
        "feature_scaling_performed": False,
        "data_modified": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_ready": False,
    }
    report["integrity_report_fingerprint"] = _hash(report)
    return report
