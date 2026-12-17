"""Reliability and calibration diagnostics for Over 2.5 probabilities.

Fixed-width bins are descriptive. Wilson intervals quantify bin outcome-rate
uncertainty under a binomial approximation; dependence, temporal validity,
source authenticity and holdout custody are not verified here.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json
import math

_SCHEMA = "omegaplus-over25-calibration-diagnostics-v1"


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def _probability(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite probability")
    number = float(value)
    if not math.isfinite(number) or not 0.0 <= number <= 1.0:
        raise ValueError(f"{field} must be a finite probability")
    return number


def _wilson(successes: int, count: int, z: float = 1.959963984540054) -> dict:
    if count == 0:
        return {"lower": None, "upper": None}
    rate = successes / count
    z2 = z * z
    denominator = 1.0 + z2 / count
    center = (rate + z2 / (2.0 * count)) / denominator
    half = z * math.sqrt(rate * (1.0 - rate) / count
                         + z2 / (4.0 * count * count)) / denominator
    return {"lower": max(0.0, center - half),
            "upper": min(1.0, center + half)}


def evaluate_over25_calibration(
    rows: Sequence[Mapping],
    *,
    minimum_sample_size: int = 100,
    bin_count: int = 10,
) -> dict:
    """Return fixed-width reliability bins and a grouped Brier decomposition."""
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
        raise ValueError("rows must be a non-empty sequence")
    if (isinstance(minimum_sample_size, bool)
            or not isinstance(minimum_sample_size, int)
            or minimum_sample_size < 2):
        raise ValueError("minimum_sample_size must be an integer of at least two")
    if isinstance(bin_count, bool) or not isinstance(bin_count, int) or not 2 <= bin_count <= 20:
        raise ValueError("bin_count must be an integer from 2 through 20")

    normalized = []
    seen = set()
    for index, raw in enumerate(rows):
        if not isinstance(raw, Mapping) or set(raw) != {
            "fixture_id", "target_over_2_5", "probability"
        }:
            raise ValueError(f"row {index} does not match the exact calibration schema")
        fixture_id = raw["fixture_id"]
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError(f"rows[{index}].fixture_id must be non-empty")
        fixture_id = fixture_id.strip()
        if fixture_id in seen:
            raise ValueError(f"duplicate fixture_id: {fixture_id}")
        seen.add(fixture_id)
        target = raw["target_over_2_5"]
        if type(target) is not int or target not in (0, 1):
            raise ValueError(f"rows[{index}].target_over_2_5 must be integer 0 or 1")
        normalized.append({
            "fixture_id": fixture_id,
            "target_over_2_5": target,
            "probability": _probability(raw["probability"], f"rows[{index}].probability"),
        })

    normalized.sort(key=lambda row: row["fixture_id"])
    n = len(normalized)
    if n < minimum_sample_size:
        raise ValueError("sample is below minimum_sample_size")
    positives = sum(row["target_over_2_5"] for row in normalized)
    if positives == 0 or positives == n:
        raise ValueError("calibration sample must contain both target classes")
    prevalence = positives / n

    buckets = [[] for _ in range(bin_count)]
    brier_sum = 0.0
    for row in normalized:
        probability = row["probability"]
        index = min(int(probability * bin_count), bin_count - 1)
        buckets[index].append(row)
        brier_sum += (probability - row["target_over_2_5"]) ** 2

    reliability = 0.0
    resolution = 0.0
    expected_calibration_error = 0.0
    maximum_calibration_error = 0.0
    bins = []
    for index, bucket in enumerate(buckets):
        lower = index / bin_count
        upper = (index + 1) / bin_count
        count = len(bucket)
        if not count:
            bins.append({
                "bin_index": index, "lower_bound_inclusive": lower,
                "upper_bound_inclusive": upper if index == bin_count - 1 else None,
                "upper_bound_exclusive": None if index == bin_count - 1 else upper,
                "count": 0, "mean_predicted_probability": None,
                "observed_over25_rate": None, "observed_rate_wilson_95pct": {
                    "lower": None, "upper": None},
            })
            continue
        mean_probability = sum(row["probability"] for row in bucket) / count
        observed_rate = sum(row["target_over_2_5"] for row in bucket) / count
        gap = abs(mean_probability - observed_rate)
        weight = count / n
        expected_calibration_error += weight * gap
        maximum_calibration_error = max(maximum_calibration_error, gap)
        reliability += weight * (mean_probability - observed_rate) ** 2
        resolution += weight * (observed_rate - prevalence) ** 2
        bins.append({
            "bin_index": index, "lower_bound_inclusive": lower,
            "upper_bound_inclusive": upper if index == bin_count - 1 else None,
            "upper_bound_exclusive": None if index == bin_count - 1 else upper,
            "count": count,
            "mean_predicted_probability": mean_probability,
            "observed_over25_rate": observed_rate,
            "observed_rate_wilson_95pct": _wilson(
                sum(row["target_over_2_5"] for row in bucket), count),
        })

    uncertainty = prevalence * (1.0 - prevalence)
    report = {
        "report_schema": "omegaplus-over25-calibration-report-v1",
        "input_fingerprint": hashlib.sha256(_canonical({
            "schema": _SCHEMA, "rows": normalized, "bin_count": bin_count
        }).encode("utf-8")).hexdigest(),
        "market": "over_2_5_total_match_goals",
        "sample_size": n,
        "positive_rate": prevalence,
        "binning_method": "fixed_width",
        "bin_count": bin_count,
        "reliability_bins": bins,
        "brier_score": brier_sum / n,
        "expected_calibration_error": expected_calibration_error,
        "maximum_calibration_error": maximum_calibration_error,
        "grouped_brier_decomposition": {
            "reliability": reliability,
            "resolution": resolution,
            "uncertainty": uncertainty,
            "reliability_minus_resolution_plus_uncertainty":
                reliability - resolution + uncertainty,
            "decomposition_is_approximate_due_to_binning": True,
        },
        "wilson_interval_method": "95pct_binomial_score_interval",
        "independence_assumed_for_binomial_intervals": True,
        "temporal_validity_verified": False,
        "holdout_custody_verified": False,
        "source_authenticity_verified": False,
        "research_only": True,
        "forecasting_authorized": False,
        "production_authorized": False,
    }
    report["report_fingerprint"] = hashlib.sha256(
        _canonical(report).encode("utf-8")
    ).hexdigest()
    return report
