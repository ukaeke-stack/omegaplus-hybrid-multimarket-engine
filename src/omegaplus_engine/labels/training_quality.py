"""Statistical quality gates for materialized historical training datasets.

This module reports dataset composition and rejects datasets that violate an
explicit caller-supplied research policy. It does not rebalance, impute,
resample, normalize, fit, or authorize a model.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import datetime
import hashlib
import json
import math
from typing import Any

_SPLITS = ("train", "validation", "test")


def _canonical_hash(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _walk_missing(value: object, prefix: str = "") -> Counter[str]:
    counts: Counter[str] = Counter()
    if isinstance(value, Mapping):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            counts.update(_walk_missing(child, path))
    elif value is None:
        counts[prefix or "$"] += 1
    return counts


def _season(kickoff: object) -> str:
    if not isinstance(kickoff, str):
        return "unknown"
    try:
        parsed = datetime.fromisoformat(kickoff.replace("Z", "+00:00"))
    except ValueError:
        return "unknown"
    if parsed.tzinfo is None:
        return "unknown"
    # Calendar year is intentionally used; competition-specific season
    # boundaries are not inferable from this dataset contract.
    return str(parsed.year)


def assess_training_dataset_quality(
    dataset: Mapping[str, Any],
    *,
    minimum_examples_per_split: int,
    minimum_examples_per_class: int,
    maximum_missing_feature_rate: float,
    maximum_exact_duplicate_rate: float = 0.0,
) -> dict[str, Any]:
    """Assess all splits against explicit thresholds and return a quality report.

    Country coverage and competition-season continuity are not fabricated:
    country metadata is absent from the materialized schema, and season labels
    are conservatively represented by kickoff calendar year.
    """
    for name, value in (
        ("minimum_examples_per_split", minimum_examples_per_split),
        ("minimum_examples_per_class", minimum_examples_per_class),
    ):
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ValueError(f"{name} must be a positive integer")
    for name, value in (
        ("maximum_missing_feature_rate", maximum_missing_feature_rate),
        ("maximum_exact_duplicate_rate", maximum_exact_duplicate_rate),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not 0 <= value <= 1:
            raise ValueError(f"{name} must be a finite number between zero and one")

    splits = dataset.get("splits")
    if not isinstance(splits, Mapping) or set(splits) != set(_SPLITS):
        raise ValueError("dataset must contain exactly train, validation, and test splits")

    report: dict[str, Any] = {}
    failures: list[str] = []
    for split in _SPLITS:
        rows = splits[split]
        if not isinstance(rows, list) or any(not isinstance(row, Mapping) for row in rows):
            raise ValueError(f"{split} must be a list of materialized example mappings")
        ids = [row.get("target_match_id") for row in rows]
        if any(not isinstance(item, str) or not item for item in ids):
            raise ValueError(f"{split} contains an example without a target_match_id")
        if len(ids) != len(set(ids)):
            raise ValueError(f"{split} contains duplicate target_match_id values")

        classes = Counter(row.get("label") for row in rows)
        if any(label not in (0, 1) for label in classes):
            raise ValueError(f"{split} contains a non-binary label")
        competition = Counter(str(row.get("competition_id") or "unknown") for row in rows)
        seasons = Counter(_season(row.get("target_kickoff_utc")) for row in rows)
        missing: Counter[str] = Counter()
        feature_value_count = 0
        exact_signatures: Counter[str] = Counter()
        for row in rows:
            features = row.get("features")
            if not isinstance(features, Mapping):
                raise ValueError(f"{split} example {row['target_match_id']} has no feature mapping")
            missing.update(_walk_missing(features))
            # Count leaves, including nulls, so the denominator is explicit.
            def leaves(value: object) -> int:
                if isinstance(value, Mapping):
                    return sum(leaves(child) for child in value.values())
                return 1
            feature_value_count += leaves(features)
            exact_signatures[_canonical_hash(features)] += 1

        null_count = sum(missing.values())
        missing_rate = null_count / feature_value_count if feature_value_count else 0.0
        duplicate_rows = sum(count - 1 for count in exact_signatures.values() if count > 1)
        duplicate_rate = duplicate_rows / len(rows) if rows else 0.0
        split_failures: list[str] = []
        if len(rows) < minimum_examples_per_split:
            split_failures.append("below_minimum_split_size")
        if min(classes.get(0, 0), classes.get(1, 0)) < minimum_examples_per_class:
            split_failures.append("class_count_below_minimum")
        if missing_rate > maximum_missing_feature_rate:
            split_failures.append("missing_feature_rate_exceeded")
        if duplicate_rate > maximum_exact_duplicate_rate:
            split_failures.append("exact_duplicate_rate_exceeded")
        failures.extend(f"{split}:{reason}" for reason in split_failures)
        report[split] = {
            "example_count": len(rows),
            "class_counts": {"under": classes.get(0, 0), "over": classes.get(1, 0)},
            "minority_class_rate": min(classes.get(0, 0), classes.get(1, 0)) / len(rows) if rows else 0.0,
            "competition_counts": dict(sorted(competition.items())),
            "calendar_year_counts": dict(sorted(seasons.items())),
            "country_coverage": "unavailable_country_metadata_not_in_schema",
            "missing_feature_value_count": null_count,
            "feature_value_count": feature_value_count,
            "missing_feature_rate": round(missing_rate, 8),
            "missing_by_feature_path": dict(sorted(missing.items())),
            "exact_duplicate_feature_rows": duplicate_rows,
            "exact_duplicate_rate": round(duplicate_rate, 8),
            "failures": split_failures,
        }

    checks = sum(len(report[split]["failures"]) == 0 for split in _SPLITS)
    score = round(100 * checks / len(_SPLITS), 2)
    policy = {
        "minimum_examples_per_split": minimum_examples_per_split,
        "minimum_examples_per_class": minimum_examples_per_class,
        "maximum_missing_feature_rate": float(maximum_missing_feature_rate),
        "maximum_exact_duplicate_rate": float(maximum_exact_duplicate_rate),
    }
    payload = {
        "quality_schema": "omegaplus-training-dataset-quality-v1",
        "dataset_fingerprint": dataset.get("dataset_fingerprint"),
        "policy": policy,
        "splits": report,
        "quality_score": score,
        "passed": not failures,
        "failures": failures,
        "near_duplicate_detection": "not_performed; no validated distance metric or feature scaling policy is defined",
        "class_rebalancing_performed": False,
        "missing_values_imputed": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_ready": False,
    }
    payload["quality_report_fingerprint"] = _canonical_hash(payload)
    return payload
