"""Read-only chronological feature stability and drift diagnostics."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
import hashlib
import json
import math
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
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _quantile(sorted_values: list[float], probability: float) -> float:
    position = (len(sorted_values) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    fraction = position - lower
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * fraction


def _bin_counts(values: list[float], cuts: list[float]) -> list[int]:
    counts = [0] * (len(cuts) + 1)
    for value in values:
        index = 0
        while index < len(cuts) and value > cuts[index]:
            index += 1
        counts[index] += 1
    return counts


def _psi(reference: list[float], comparison: list[float], bin_count: int) -> float:
    ordered = sorted(reference)
    cuts = sorted(set(_quantile(ordered, i / bin_count) for i in range(1, bin_count)))
    ref_counts = _bin_counts(reference, cuts)
    cmp_counts = _bin_counts(comparison, cuts)
    # Additive smoothing keeps empty bins finite and deterministic.
    ref_total = sum(ref_counts) + 0.5 * len(ref_counts)
    cmp_total = sum(cmp_counts) + 0.5 * len(cmp_counts)
    score = 0.0
    for left, right in zip(ref_counts, cmp_counts):
        p = (left + 0.5) / ref_total
        q = (right + 0.5) / cmp_total
        score += (q - p) * math.log(q / p)
    return round(score, 8)


def audit_historical_feature_drift(
    dataset: Mapping[str, Any],
    *,
    maximum_population_stability_index: float = 0.20,
    maximum_missingness_delta: float = 0.10,
    minimum_non_null_values: int = 5,
    bin_count: int = 10,
) -> dict[str, Any]:
    """Compare validation/test feature distributions with the chronological train baseline.

    Required shape: {"splits": {"train": [...], "validation": [...], "test": [...]}}.
    Each row contains target_match_id, target_kickoff_utc, and a features mapping
    whose values are finite numbers or null. Missing keys count as missing values.
    """
    for name, value in (
        ("maximum_population_stability_index", maximum_population_stability_index),
        ("maximum_missingness_delta", maximum_missingness_delta),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value < 0:
            raise ValueError(f"{name} must be a finite non-negative number")
    if isinstance(minimum_non_null_values, bool) or not isinstance(minimum_non_null_values, int) or minimum_non_null_values < 2:
        raise ValueError("minimum_non_null_values must be an integer of at least two")
    if isinstance(bin_count, bool) or not isinstance(bin_count, int) or bin_count < 2 or bin_count > 100:
        raise ValueError("bin_count must be an integer between 2 and 100")

    splits = dataset.get("splits")
    if not isinstance(splits, Mapping) or set(splits) != {"train", "validation", "test"}:
        raise ValueError("dataset must contain exactly train, validation, and test splits")

    normalized: dict[str, list[tuple[datetime, Mapping[str, Any]]]] = {}
    ids: set[str] = set()
    feature_names: set[str] = set()
    for split in ("train", "validation", "test"):
        rows = splits[split]
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"{split} must be a non-empty list")
        parsed_rows = []
        for index, row in enumerate(rows):
            if not isinstance(row, Mapping):
                raise ValueError(f"{split}[{index}] must be an object")
            target = row.get("target_match_id")
            if not isinstance(target, str) or not target.strip() or target in ids:
                raise ValueError(f"{split}[{index}] has a missing or duplicate target_match_id")
            ids.add(target)
            timestamp = _timestamp(row.get("target_kickoff_utc"), f"{split}[{index}].target_kickoff_utc")
            features = row.get("features")
            if not isinstance(features, Mapping) or not features:
                raise ValueError(f"{split}[{index}].features must be a non-empty mapping")
            for name, value in features.items():
                if not isinstance(name, str) or not name.strip():
                    raise ValueError("feature names must be non-empty strings")
                if value is not None and (
                    isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(float(value))
                ):
                    raise ValueError(f"feature {name} must be finite numeric data or null")
                feature_names.add(name)
            parsed_rows.append((timestamp, features))
        parsed_rows.sort(key=lambda item: item[0])
        normalized[split] = parsed_rows

    train_end = max(item[0] for item in normalized["train"])
    validation_start = min(item[0] for item in normalized["validation"])
    validation_end = max(item[0] for item in normalized["validation"])
    test_start = min(item[0] for item in normalized["test"])
    if train_end > validation_start or validation_end > test_start:
        raise ValueError("splits must be chronologically ordered: train, validation, then test")

    violations: list[str] = []
    feature_reports: dict[str, Any] = {}
    comparisons = {}
    for split in ("validation", "test"):
        comparisons[split] = {
            "start_utc": min(item[0] for item in normalized[split]).isoformat(),
            "end_utc": max(item[0] for item in normalized[split]).isoformat(),
            "row_count": len(normalized[split]),
        }

    for feature in sorted(feature_names):
        baseline_values = [float(row[feature]) for _, row in normalized["train"] if row.get(feature) is not None]
        baseline_missing = 1 - len(baseline_values) / len(normalized["train"])
        if len(baseline_values) < minimum_non_null_values:
            violations.append(f"insufficient_reference_values:{feature}")
            feature_reports[feature] = {
                "reference_non_null_count": len(baseline_values),
                "reference_missingness_rate": round(baseline_missing, 8),
                "comparisons": {},
                "assessable": False,
            }
            continue
        feature_comparisons = {}
        for split in ("validation", "test"):
            split_rows = normalized[split]
            values = [float(row[feature]) for _, row in split_rows if row.get(feature) is not None]
            missing_rate = 1 - len(values) / len(split_rows)
            missing_delta = round(missing_rate - baseline_missing, 8)
            if len(values) < minimum_non_null_values:
                violations.append(f"insufficient_comparison_values:{feature}:{split}")
                psi = None
            else:
                psi = _psi(baseline_values, values, bin_count)
                if psi > maximum_population_stability_index:
                    violations.append(f"feature_distribution_drift:{feature}:{split}")
            if abs(missing_delta) > maximum_missingness_delta:
                violations.append(f"feature_missingness_drift:{feature}:{split}")
            feature_comparisons[split] = {
                "comparison_non_null_count": len(values),
                "comparison_missingness_rate": round(missing_rate, 8),
                "missingness_delta_vs_train": missing_delta,
                "population_stability_index": psi,
                "distribution_drift": psi is not None and psi > maximum_population_stability_index,
                "missingness_drift": abs(missing_delta) > maximum_missingness_delta,
            }
        feature_reports[feature] = {
            "reference_non_null_count": len(baseline_values),
            "reference_missingness_rate": round(baseline_missing, 8),
            "comparisons": feature_comparisons,
            "assessable": True,
        }

    report: dict[str, Any] = {
        "feature_drift_schema": "omegaplus-historical-feature-drift-v1",
        "dataset_fingerprint": dataset.get("dataset_fingerprint"),
        "split_windows": {
            "train": {
                "start_utc": min(item[0] for item in normalized["train"]).isoformat(),
                "end_utc": train_end.isoformat(),
                "row_count": len(normalized["train"]),
            },
            "validation": comparisons["validation"],
            "test": comparisons["test"],
        },
        "feature_count": len(feature_names),
        "features": feature_reports,
        "thresholds": {
            "maximum_population_stability_index": maximum_population_stability_index,
            "maximum_missingness_delta": maximum_missingness_delta,
            "minimum_non_null_values": minimum_non_null_values,
            "bin_count": bin_count,
        },
        "violations": sorted(set(violations)),
        "passed": not violations,
        "assessment_scope": "chronological_feature_stability_only",
        "data_modified": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_ready": False,
    }
    report["report_fingerprint"] = _fingerprint(report)
    return report
