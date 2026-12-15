"""Versioned training-input contract validation; never materializes examples."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import hashlib
import json
import math


_SPLITS = ("train", "validation", "test")
_FEATURE_FAMILIES = (
    "home_team_overall",
    "home_team_at_home",
    "away_team_overall",
    "away_team_away",
    "head_to_head_home_perspective",
    "competition",
)
_TEAM_METRICS = (
    "matches",
    "goals_for_avg",
    "goals_against_avg",
    "points_per_match",
    "clean_sheet_rate",
    "over_2_5_rate",
)
_COMPETITION_METRICS = ("matches", "goals_per_match", "over_2_5_rate")
_PROVENANCE_FIELDS = (
    "match_id",
    "available_at_utc",
    "availability_evidence_ref",
    "source_id",
    "source_url",
    "licence_reference",
)
_CONTRACT_SCHEMA = "omegaplus-training-dataset-contract-v1"


def _hash(payload: Mapping[str, object]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _parse_time(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _finite_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{field} must be a finite number")
    return float(value)


def _validate_feature_family(
    family: str,
    values: object,
    provenance: object,
    *,
    target_id: str,
    target_kickoff: datetime,
) -> tuple[int, int]:
    if not isinstance(values, Mapping):
        raise ValueError(f"{family} feature values must be a mapping")
    expected_metrics = _COMPETITION_METRICS if family == "competition" else _TEAM_METRICS
    if set(values) != set(expected_metrics):
        raise ValueError(f"{family} metrics do not match the versioned feature schema")
    count = values.get("matches")
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        raise ValueError(f"{family}.matches must be a non-negative integer")
    if not isinstance(provenance, list):
        raise ValueError(f"{family} provenance must be a list")
    if len(provenance) != count:
        raise ValueError(f"{family} provenance count does not match its matches feature")
    missing = 0
    numeric_fields = [name for name in expected_metrics if name != "matches"]
    for name in numeric_fields:
        value = values[name]
        if value is None:
            missing += 1
            continue
        number = _finite_number(value, f"{family}.{name}")
        if name in {"clean_sheet_rate", "over_2_5_rate"} and not 0 <= number <= 1:
            raise ValueError(f"{family}.{name} must be between 0 and 1")
        if name == "points_per_match" and not 0 <= number <= 3:
            raise ValueError(f"{family}.{name} must be between 0 and 3")
        if name in {"goals_for_avg", "goals_against_avg", "goals_per_match"} and number < 0:
            raise ValueError(f"{family}.{name} cannot be negative")
    if count == 0 and any(values[name] is not None for name in numeric_fields):
        raise ValueError(f"{family} with zero matches must use null aggregate values")
    if count > 0 and any(values[name] is None for name in numeric_fields):
        raise ValueError(f"{family} with observations cannot have null aggregate values")
    seen_sources: set[str] = set()
    for index, item in enumerate(provenance):
        if not isinstance(item, Mapping) or set(item) != set(_PROVENANCE_FIELDS):
            raise ValueError(f"{family} provenance[{index}] does not match the provenance schema")
        source_match_id = item.get("match_id")
        if not isinstance(source_match_id, str) or not source_match_id.strip():
            raise ValueError(f"{family} provenance[{index}] has no source match ID")
        if source_match_id == target_id or source_match_id in seen_sources:
            raise ValueError(f"{family} provenance contains target self-reference or duplicate source")
        seen_sources.add(source_match_id)
        available = _parse_time(item.get("available_at_utc"), f"{family} provenance availability")
        if available >= target_kickoff:
            raise ValueError(f"{family} provenance source was not available before target kickoff")
        for field in _PROVENANCE_FIELDS[2:]:
            value = item.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{family} provenance[{index}] lacks {field}")
    return count, missing


def validate_training_dataset_contract(
    *,
    alignment_report: Mapping[str, object],
    partitioned_features: Mapping[str, object],
    label_artifact: Mapping[str, object],
    market_id: str,
) -> dict[str, object]:
    """Validate candidate inputs and emit a contract receipt, not training rows."""
    if not isinstance(alignment_report, Mapping):
        raise ValueError("alignment_report must be a mapping")
    if alignment_report.get("alignment_schema") != "omegaplus-feature-label-alignment-v1":
        raise ValueError("unsupported feature-label alignment report")
    if alignment_report.get("alignment_complete") is not True:
        raise ValueError("training contract requires complete feature-label alignment")
    if alignment_report.get("feature_label_values_joined") is not False:
        raise ValueError("alignment report must confirm feature/label separation")
    if alignment_report.get("training_examples_materialized") is not False:
        raise ValueError("alignment report must not already contain materialized examples")
    if market_id != "over_2_5":
        raise ValueError("only the Over 2.5 training-label contract is implemented")
    if not isinstance(partitioned_features, Mapping) or partitioned_features.get("assembly_schema") != "omegaplus-partitioned-point-in-time-features-v1":
        raise ValueError("unsupported partitioned feature artifact")
    if not isinstance(label_artifact, Mapping) or label_artifact.get("label_schema") != "omegaplus-separate-historical-labels-v1":
        raise ValueError("unsupported separate label artifact")
    feature_fp = partitioned_features.get("assembly_fingerprint")
    label_fp = label_artifact.get("label_fingerprint")
    if alignment_report.get("feature_assembly_fingerprint") != feature_fp:
        raise ValueError("alignment report references a different feature artifact")
    if alignment_report.get("label_fingerprint") != label_fp:
        raise ValueError("alignment report references a different label artifact")
    if label_artifact.get("market_id") != market_id or alignment_report.get("market_id") != market_id:
        raise ValueError("market identity differs across training inputs")
    for field in ("partition_fingerprint", "eligibility_dataset_fingerprint"):
        if alignment_report.get(field) != partitioned_features.get(
            "partition_fingerprint" if field == "partition_fingerprint" else "eligibility_dataset_fingerprint"
        ) or alignment_report.get(field) != label_artifact.get(field):
            raise ValueError(f"{field} differs across training inputs")

    split_features = partitioned_features.get("splits")
    split_labels = label_artifact.get("labels_by_split")
    split_counts = alignment_report.get("feature_counts")
    label_counts = alignment_report.get("label_counts")
    if not isinstance(split_features, Mapping) or set(split_features) != set(_SPLITS):
        raise ValueError("feature artifact must contain exactly train, validation, and test")
    if not isinstance(split_labels, Mapping) or set(split_labels) != set(_SPLITS):
        raise ValueError("label artifact must contain exactly train, validation, and test")
    if not isinstance(split_counts, Mapping) or not isinstance(label_counts, Mapping):
        raise ValueError("alignment report lacks split counts")

    feature_names = [
        f"{family}.{metric}"
        for family in _FEATURE_FAMILIES
        for metric in (_COMPETITION_METRICS if family == "competition" else _TEAM_METRICS)
        if metric != "matches"
    ]
    split_receipts: dict[str, dict[str, object]] = {}
    for split in _SPLITS:
        block = split_features[split]
        labels = split_labels[split]
        if not isinstance(block, Mapping) or not isinstance(labels, Mapping):
            raise ValueError(f"{split} feature/label blocks must be mappings")
        rows = block.get("feature_rows")
        if not isinstance(rows, list) or block.get("target_count") != len(rows):
            raise ValueError(f"{split} feature row count is inconsistent")
        if split_counts.get(split) != len(rows) or label_counts.get(split) != len(labels):
            raise ValueError(f"{split} alignment counts do not match artifact contents")
        label_ids = set(labels)
        target_ids: set[str] = set()
        missing_by_feature = {name: 0 for name in feature_names}
        total_by_feature = {name: 0 for name in feature_names}
        for row in rows:
            if not isinstance(row, Mapping):
                raise ValueError(f"{split} contains a malformed feature row")
            if set(row) != {
                "target_match_id", "target_kickoff_utc", "competition_id",
                "home_team_id", "away_team_id", "feature_version",
                "features", "provenance", "source_match_count",
            }:
                raise ValueError(f"{split} feature row has unsupported or target-outcome fields")
            target_id = row.get("target_match_id")
            if not isinstance(target_id, str) or not target_id.strip() or target_id in target_ids:
                raise ValueError(f"{split} contains an invalid or duplicate target ID")
            target_ids.add(target_id)
            if row.get("feature_version") != "historical-pit-assembly-v1":
                raise ValueError(f"{split} target {target_id} has an unsupported feature version")
            kickoff = _parse_time(row.get("target_kickoff_utc"), f"{split} target kickoff")
            features = row.get("features")
            provenance = row.get("provenance")
            if not isinstance(features, Mapping) or set(features) != set(_FEATURE_FAMILIES):
                raise ValueError(f"{split} target {target_id} feature families do not match schema")
            if not isinstance(provenance, Mapping) or set(provenance) != set(_FEATURE_FAMILIES):
                raise ValueError(f"{split} target {target_id} provenance families do not match schema")
            source_ids: set[str] = set()
            for family in _FEATURE_FAMILIES:
                count, missing = _validate_feature_family(
                    family, features[family], provenance[family],
                    target_id=target_id, target_kickoff=kickoff,
                )
                if family == "competition" and count > row.get("source_match_count", -1):
                    raise ValueError(f"{split} target {target_id} has impossible competition history count")
                for metric in (_COMPETITION_METRICS if family == "competition" else _TEAM_METRICS):
                    if metric == "matches":
                        continue
                    name = f"{family}.{metric}"
                    total_by_feature[name] += 1
                    missing_by_feature[name] += int(features[family][metric] is None)
                source_ids.update(item["match_id"] for item in provenance[family])
            if not isinstance(row.get("source_match_count"), int) or isinstance(row.get("source_match_count"), bool) or row["source_match_count"] < len(source_ids):
                raise ValueError(f"{split} target {target_id} source_match_count is inconsistent with provenance")
        if target_ids != label_ids:
            raise ValueError(f"{split} feature targets and labels are not an exact one-to-one set")
        if not target_ids and labels:
            raise ValueError(f"{split} has labels without feature targets")
        split_receipts[split] = {
            "target_count": len(target_ids),
            "label_count": len(label_ids),
            "missing_values_by_feature": missing_by_feature,
            "missing_value_rate_by_feature": {
                name: (missing_by_feature[name] / total_by_feature[name] if total_by_feature[name] else 0.0)
                for name in feature_names
            },
        }

    contract_payload = {
        "contract_schema": _CONTRACT_SCHEMA,
        "market_id": market_id,
        "feature_assembly_fingerprint": feature_fp,
        "label_fingerprint": label_fp,
        "partition_fingerprint": alignment_report["partition_fingerprint"],
        "eligibility_dataset_fingerprint": alignment_report["eligibility_dataset_fingerprint"],
        "feature_names": feature_names,
        "label_encoding": {"under": 0, "over": 1},
        "missing_value_policy": "preserve_null; no imputation in this validation boundary",
        "numeric_policy": "finite numeric values only; rates in [0,1]; points per match in [0,3]",
        "split_receipts": split_receipts,
    }
    return {
        "contract_schema": _CONTRACT_SCHEMA,
        "contract_fingerprint": _hash(contract_payload),
        "market_id": market_id,
        "feature_names": feature_names,
        "feature_count": len(feature_names),
        "label_encoding": {"under": 0, "over": 1},
        "missing_value_policy": "preserve_null; no imputation in this validation boundary",
        "numeric_policy": "finite numeric values only; rates in [0,1]; points per match in [0,3]",
        "split_receipts": split_receipts,
        "feature_label_values_joined": False,
        "training_examples_materialized": False,
        "model_training_authorized": False,
        "production_ready": False,
        "limitations": [
            "This validates the versioned feature/label input contract only.",
            "Nulls are measured and preserved; no imputation, scaling, encoding or sampling is performed.",
            "Label encoding is specified but label values are not joined to feature rows.",
            "This does not materialize training examples, fit models, evaluate forecasts or authorize production.",
        ],
    }
