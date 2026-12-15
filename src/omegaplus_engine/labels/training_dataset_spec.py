"""Versioned training-dataset contract; validates schemas without materializing rows."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json
import math
import re

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.labels.training_alignment import validate_feature_label_alignment


_SPLITS = ("train", "validation", "test")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_FEATURE_FAMILIES = (
    "home_team_overall",
    "home_team_at_home",
    "away_team_overall",
    "away_team_away",
    "head_to_head_home_perspective",
)
_RATE_FIELDS = ("points_per_match", "clean_sheet_rate", "over_2_5_rate")
_AVERAGE_FIELDS = ("goals_for_avg", "goals_against_avg")
_PROVENANCE_FAMILIES = (*_FEATURE_FAMILIES, "competition")


def _hash(payload: Mapping[str, object]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _number(value: object, field: str, *, nullable: bool = False) -> bool:
    if value is None:
        if nullable:
            return True
        raise ValueError(f"{field} must not be null")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{field} must be a finite number")
    return False


def _validate_feature_row(row: Mapping[str, object], target_id: str) -> dict[str, int]:
    if row.get("feature_version") != "historical-pit-assembly-v1":
        raise ValueError(f"feature row {target_id} has an unsupported feature version")
    features = row.get("features")
    provenance = row.get("provenance")
    if not isinstance(features, Mapping) or set(features) != {*_FEATURE_FAMILIES, "competition"}:
        raise ValueError(f"feature row {target_id} has an unsupported feature-family schema")
    if not isinstance(provenance, Mapping) or set(provenance) != set(_PROVENANCE_FAMILIES):
        raise ValueError(f"feature row {target_id} has incomplete provenance families")

    missing: dict[str, int] = {}
    for family in _FEATURE_FAMILIES:
        values = features.get(family)
        if not isinstance(values, Mapping):
            raise ValueError(f"feature row {target_id} family {family} must be a mapping")
        expected = {"matches", *_AVERAGE_FIELDS, *_RATE_FIELDS}
        if set(values) != expected:
            raise ValueError(f"feature row {target_id} family {family} has unexpected fields")
        count = values.get("matches")
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            raise ValueError(f"feature row {target_id} family {family}.matches must be a non-negative integer")
        for field in (*_AVERAGE_FIELDS, *_RATE_FIELDS):
            is_missing = _number(values.get(field), f"{family}.{field}", nullable=True)
            if is_missing:
                missing[f"{family}.{field}"] = 1
            elif field in _RATE_FIELDS:
                upper_bound = 3 if field == "points_per_match" else 1
                if not 0 <= float(values[field]) <= upper_bound:
                    raise ValueError(f"{family}.{field} must be between zero and {upper_bound}")
    competition = features.get("competition")
    if not isinstance(competition, Mapping) or set(competition) != {"matches", "goals_per_match", "over_2_5_rate"}:
        raise ValueError(f"feature row {target_id} has an invalid competition feature schema")
    count = competition.get("matches")
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        raise ValueError(f"feature row {target_id} competition.matches must be a non-negative integer")
    for field in ("goals_per_match", "over_2_5_rate"):
        is_missing = _number(competition.get(field), f"competition.{field}", nullable=True)
        if is_missing:
            missing[f"competition.{field}"] = 1
        elif field == "over_2_5_rate" and not 0 <= float(competition[field]) <= 1:
            raise ValueError("competition.over_2_5_rate must be between zero and one")
    source_count = row.get("source_match_count")
    if not isinstance(source_count, int) or isinstance(source_count, bool) or source_count < 0:
        raise ValueError(f"feature row {target_id} source_match_count must be a non-negative integer")

    for family in _PROVENANCE_FAMILIES:
        entries = provenance[family]
        if not isinstance(entries, list):
            raise ValueError(f"feature row {target_id} provenance {family} must be a list")
        seen_sources: set[str] = set()
        for entry in entries:
            if not isinstance(entry, Mapping):
                raise ValueError(f"feature row {target_id} provenance {family} contains a malformed entry")
            match_id = entry.get("match_id")
            if not isinstance(match_id, str) or not match_id or match_id == target_id or match_id in seen_sources:
                raise ValueError(f"feature row {target_id} provenance {family} has invalid or repeated source IDs")
            seen_sources.add(match_id)
            for field in ("available_at_utc", "availability_evidence_ref", "source_id", "source_url", "licence_reference"):
                value = entry.get(field)
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"feature row {target_id} provenance {family} lacks {field}")
    return missing


def build_training_dataset_specification(
    records: Sequence[CanonicalMatchV2],
    *,
    eligibility_manifest: Mapping[str, object],
    partition_manifest: Mapping[str, object],
    partitioned_features: Mapping[str, object],
    label_artifact: Mapping[str, object],
    market_id: str,
) -> dict[str, object]:
    """Validate feature/label contracts and emit a reproducible schema-only spec.

    No feature values or label values are joined or serialized into training
    examples. Null values are preserved and reported; no imputation occurs.
    """
    alignment = validate_feature_label_alignment(
        records,
        eligibility_manifest=eligibility_manifest,
        partition_manifest=partition_manifest,
        partitioned_features=partitioned_features,
        label_artifact=label_artifact,
        market_id=market_id,
    )
    if alignment["alignment_complete"] is not True:
        raise ValueError("training dataset specification requires complete feature-label coverage")
    if market_id != "over_2_5":
        raise ValueError("only the Over 2.5 training label schema is implemented")

    missing_counts: dict[str, int] = {}
    target_counts: dict[str, int] = {}
    for split in _SPLITS:
        block = partitioned_features["splits"][split]
        feature_rows = block["feature_rows"]
        target_counts[split] = len(feature_rows)
        for row in feature_rows:
            target_id = row["target_match_id"]
            for path, count in _validate_feature_row(row, target_id).items():
                missing_counts[path] = missing_counts.get(path, 0) + count
        labels = label_artifact["labels_by_split"][split]
        for target_id, label in labels.items():
            if not isinstance(label, Mapping) or label.get("outcome") not in {"over", "under"}:
                raise ValueError(f"label {target_id} cannot be encoded under the Over 2.5 contract")
            if label.get("result_status") != "final":
                raise ValueError(f"label {target_id} is not a confirmed final result")

    feature_schema = {
        "feature_version": "historical-pit-assembly-v1",
        "families": {
            family: {
                "matches": "integer_non_negative",
                "goals_for_avg": "number_nullable",
                "goals_against_avg": "number_nullable",
                "points_per_match": "number_nullable",
                "clean_sheet_rate": "number_nullable",
                "over_2_5_rate": "number_nullable",
            } for family in _FEATURE_FAMILIES
        },
        "competition": {
            "matches": "integer_non_negative",
            "goals_per_match": "number_nullable",
            "over_2_5_rate": "number_nullable",
        },
        "missing_value_policy": "preserve_null_and_report; no_imputation",
        "provenance_required": True,
    }
    label_schema = {
        "market_id": market_id,
        "label_schema": "historical-outcome-label-v1",
        "source_outcome_type": "categorical",
        "encoded_type": "integer_binary",
        "encoding": {"under": 0, "over": 1},
        "result_status_required": "final",
    }
    specification_payload = {
        "dataset_spec_schema": "omegaplus-training-dataset-spec-v1",
        "market_id": market_id,
        "feature_schema": feature_schema,
        "label_schema": label_schema,
        "feature_assembly_fingerprint": alignment["feature_assembly_fingerprint"],
        "label_fingerprint": alignment["label_fingerprint"],
        "partition_fingerprint": alignment["partition_fingerprint"],
        "eligibility_dataset_fingerprint": alignment["eligibility_dataset_fingerprint"],
        "alignment_fingerprint": alignment["alignment_fingerprint"],
        "target_counts": target_counts,
        "missing_value_counts": dict(sorted(missing_counts.items())),
    }
    return {
        **specification_payload,
        "dataset_spec_fingerprint": _hash(specification_payload),
        "feature_label_values_joined": False,
        "training_examples_materialized": False,
        "missing_values_imputed": False,
        "model_training_authorized": False,
        "production_ready": False,
        "limitations": [
            "This artifact specifies and validates schemas only; it contains no row-level training examples.",
            "Feature nulls are preserved and counted; no imputation or normalization is performed.",
            "Label encoding is specified but label values are not joined to feature values.",
            "Source rights and data representativeness are not independently certified by this specification.",
            "Model training, evaluation, forecasting and production use are not authorized.",
        ],
    }
