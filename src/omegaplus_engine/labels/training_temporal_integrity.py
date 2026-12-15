"""Fail-closed audit for historical feature leakage and temporal integrity."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
import hashlib
import json
from typing import Any


def _timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed


def _fingerprint(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def audit_feature_temporal_integrity(
    dataset: Mapping[str, Any],
    *,
    prediction_cutoff_field: str = "prediction_cutoff_utc",
    require_feature_availability_timestamp: bool = True,
) -> dict[str, Any]:
    """Audit whether every supplied feature was knowable at its prediction cutoff.

    Dataset shape:
      splits: train/validation/test arrays.
      Each row has target_match_id, target_kickoff_utc, prediction_cutoff_utc
      (or the configured cutoff field), and features mapping feature name to:
        {"value": scalar, "available_at_utc": timestamp,
         "source_event_time_utc": timestamp (optional),
         "ingested_at_utc": timestamp (optional),
         "depends_on_target_outcome": bool (optional),
         "dependency_match_ids": [match ids] (optional)}.

    The audit deliberately requires explicit feature availability metadata by
    default. Event time alone is insufficient: a statistic can describe an
    earlier event but arrive after the forecast cutoff.
    """
    if not isinstance(prediction_cutoff_field, str) or not prediction_cutoff_field.strip():
        raise ValueError("prediction_cutoff_field must be a non-empty string")
    if not isinstance(require_feature_availability_timestamp, bool):
        raise ValueError("require_feature_availability_timestamp must be boolean")

    splits = dataset.get("splits")
    if not isinstance(splits, Mapping) or set(splits) != {"train", "validation", "test"}:
        raise ValueError("dataset must contain exactly train, validation, and test splits")

    violations: list[str] = []
    row_reports: list[dict[str, Any]] = []
    feature_names: set[str] = set()
    seen_ids: set[str] = set()
    split_windows: dict[str, dict[str, Any]] = {}

    for split in ("train", "validation", "test"):
        rows = splits[split]
        if not isinstance(rows, list):
            raise ValueError(f"{split} must be a list")
        cutoff_values: list[datetime] = []
        kickoff_values: list[datetime] = []
        for index, row in enumerate(rows):
            prefix = f"{split}[{index}]"
            if not isinstance(row, Mapping):
                raise ValueError(f"{prefix} must be an object")
            match_id = row.get("target_match_id")
            if not isinstance(match_id, str) or not match_id.strip() or match_id in seen_ids:
                raise ValueError(f"{prefix} has a missing or duplicate target_match_id")
            seen_ids.add(match_id)
            kickoff = _timestamp(row.get("target_kickoff_utc"), f"{prefix}.target_kickoff_utc")
            cutoff = _timestamp(row.get(prediction_cutoff_field), f"{prefix}.{prediction_cutoff_field}")
            if cutoff > kickoff:
                violations.append(f"prediction_cutoff_after_kickoff:{split}:{match_id}")
            kickoff_values.append(kickoff)
            cutoff_values.append(cutoff)

            features = row.get("features")
            if not isinstance(features, Mapping) or not features:
                raise ValueError(f"{prefix}.features must be a non-empty mapping")
            row_feature_reports = []
            for feature_name, feature in features.items():
                if not isinstance(feature_name, str) or not feature_name.strip():
                    raise ValueError(f"{prefix} contains an invalid feature name")
                feature_names.add(feature_name)
                feature_prefix = f"{prefix}.features.{feature_name}"
                if not isinstance(feature, Mapping) or "value" not in feature:
                    raise ValueError(f"{feature_prefix} must be an object containing value")
                if isinstance(feature.get("depends_on_target_outcome"), bool):
                    if feature["depends_on_target_outcome"]:
                        violations.append(f"feature_depends_on_target_outcome:{split}:{match_id}:{feature_name}")
                elif "depends_on_target_outcome" in feature:
                    raise ValueError(f"{feature_prefix}.depends_on_target_outcome must be boolean")

                dependency_ids = feature.get("dependency_match_ids", [])
                if not isinstance(dependency_ids, list) or any(not isinstance(item, str) or not item.strip() for item in dependency_ids):
                    raise ValueError(f"{feature_prefix}.dependency_match_ids must be a list of non-empty strings")
                if match_id in dependency_ids:
                    violations.append(f"feature_references_own_target_match:{split}:{match_id}:{feature_name}")

                availability_value = feature.get("available_at_utc")
                availability = None
                if availability_value is None:
                    if require_feature_availability_timestamp:
                        violations.append(f"feature_availability_timestamp_missing:{split}:{match_id}:{feature_name}")
                else:
                    availability = _timestamp(availability_value, f"{feature_prefix}.available_at_utc")
                    if availability > cutoff:
                        violations.append(f"feature_unavailable_at_prediction_cutoff:{split}:{match_id}:{feature_name}")

                event_value = feature.get("source_event_time_utc")
                event_time = None
                if event_value is not None:
                    event_time = _timestamp(event_value, f"{feature_prefix}.source_event_time_utc")
                    if event_time > cutoff:
                        violations.append(f"feature_source_event_after_prediction_cutoff:{split}:{match_id}:{feature_name}")

                ingestion_value = feature.get("ingested_at_utc")
                ingestion_time = None
                if ingestion_value is not None:
                    ingestion_time = _timestamp(ingestion_value, f"{feature_prefix}.ingested_at_utc")
                    if ingestion_time > cutoff:
                        violations.append(f"feature_ingested_after_prediction_cutoff:{split}:{match_id}:{feature_name}")

                # A post-kickoff feature event is never acceptable for a pre-match cutoff,
                # even if a provider incorrectly claims it was available earlier.
                if event_time is not None and event_time > kickoff:
                    violations.append(f"feature_source_event_after_target_kickoff:{split}:{match_id}:{feature_name}")

                row_feature_reports.append({
                    "feature_name": feature_name,
                    "availability_timestamp_present": availability is not None,
                    "available_at_or_before_cutoff": availability is not None and availability <= cutoff,
                    "source_event_timestamp_present": event_time is not None,
                    "source_event_at_or_before_cutoff": event_time is None or event_time <= cutoff,
                    "ingestion_timestamp_present": ingestion_time is not None,
                    "ingested_at_or_before_cutoff": ingestion_time is None or ingestion_time <= cutoff,
                })
            row_reports.append({
                "split": split,
                "target_match_id": match_id,
                "target_kickoff_utc": row["target_kickoff_utc"],
                "prediction_cutoff_utc": row[prediction_cutoff_field],
                "feature_count": len(row_feature_reports),
                "features": sorted(row_feature_reports, key=lambda item: item["feature_name"]),
            })

        if rows:
            split_windows[split] = {
                "row_count": len(rows),
                "earliest_prediction_cutoff_utc": min(cutoff_values).isoformat(),
                "latest_prediction_cutoff_utc": max(cutoff_values).isoformat(),
                "earliest_target_kickoff_utc": min(kickoff_values).isoformat(),
                "latest_target_kickoff_utc": max(kickoff_values).isoformat(),
            }
        else:
            split_windows[split] = {"row_count": 0}

    # Require temporal ordering of split windows to avoid future observations
    # entering an earlier training partition.
    if all(split_windows[name]["row_count"] for name in ("train", "validation", "test")):
        if (
            _timestamp(split_windows["train"]["latest_prediction_cutoff_utc"], "train latest cutoff")
            > _timestamp(split_windows["validation"]["earliest_prediction_cutoff_utc"], "validation earliest cutoff")
            or _timestamp(split_windows["validation"]["latest_prediction_cutoff_utc"], "validation latest cutoff")
            > _timestamp(split_windows["test"]["earliest_prediction_cutoff_utc"], "test earliest cutoff")
        ):
            violations.append("dataset_splits_not_chronologically_ordered")

    report: dict[str, Any] = {
        "temporal_integrity_schema": "omegaplus-feature-temporal-integrity-v1",
        "dataset_fingerprint": dataset.get("dataset_fingerprint"),
        "prediction_cutoff_field": prediction_cutoff_field,
        "require_feature_availability_timestamp": require_feature_availability_timestamp,
        "split_windows": split_windows,
        "row_count": len(row_reports),
        "feature_count": len(feature_names),
        "feature_names": sorted(feature_names),
        "rows": sorted(row_reports, key=lambda item: (item["split"], item["target_match_id"])),
        "violations": sorted(set(violations)),
        "passed": not violations,
        "assessment_scope": "feature_availability_and_temporal_leakage_only",
        "data_modified": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_ready": False,
    }
    report["report_fingerprint"] = _fingerprint(report)
    return report
