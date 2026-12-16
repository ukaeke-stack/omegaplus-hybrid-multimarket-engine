"""Descriptive calibration and uncertainty diagnostics for MODEL-08 evidence.

This module consumes an existing validation evaluation artifact. It does not
refit a model, access another data partition, or authorize promotion.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

_WILSON_Z_95 = 1.959963984540054


def _wilson_interval(successes: int, count: int) -> tuple[float, float]:
    if count < 1:
        raise ValueError("Wilson interval requires a non-empty bin")
    p = successes / count
    z2 = _WILSON_Z_95 ** 2
    denominator = 1.0 + z2 / count
    center = (p + z2 / (2.0 * count)) / denominator
    margin = (_WILSON_Z_95 * math.sqrt(p * (1.0 - p) / count + z2 / (4.0 * count * count))) / denominator
    return max(0.0, center - margin), min(1.0, center + margin)


def summarize_dixon_coles_reliability(
    evaluation: Mapping[str, Any],
    *,
    bin_count: int = 10,
) -> dict[str, Any]:
    """Return equal-width reliability bins with Wilson 95% frequency intervals.

    The input must be a MODEL-08 validation-only artifact. Bins use candidate
    probabilities and include p=1.0 in the final bin. ECE/MCE are descriptive,
    sample-dependent summaries, not hypothesis tests or promotion criteria.
    """
    if not isinstance(evaluation, Mapping):
        raise ValueError("evaluation must be a MODEL-08 mapping")
    if evaluation.get("status") != "validation_evaluation_only":
        raise ValueError("evaluation must have validation_evaluation_only status")
    if evaluation.get("market_id") != "over_2_5":
        raise ValueError("reliability summary is restricted to Over 2.5")
    if evaluation.get("promotion_eligible") is not False or evaluation.get("test_partition_accessed") is not False:
        raise ValueError("evaluation has invalid downstream or test-partition boundary flags")
    if isinstance(bin_count, bool) or not isinstance(bin_count, int) or not 2 <= bin_count <= 50:
        raise ValueError("bin_count must be an integer between 2 and 50")
    rows = evaluation.get("scored_rows")
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
        raise ValueError("evaluation must contain non-empty scored_rows")

    normalized = []
    seen = set()
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"scored_rows[{index}] must be a mapping")
        match_id = row.get("match_id")
        if not isinstance(match_id, str) or not match_id.strip() or match_id in seen:
            raise ValueError("scored_rows must contain unique non-empty match IDs")
        seen.add(match_id)
        probability = row.get("candidate_probability")
        outcome = row.get("outcome_over_2_5")
        if isinstance(probability, bool) or not isinstance(probability, (int, float)):
            raise ValueError(f"{match_id} candidate_probability must be numeric")
        probability = float(probability)
        if not math.isfinite(probability) or not 0.0 <= probability <= 1.0:
            raise ValueError(f"{match_id} candidate_probability must be finite and in [0, 1]")
        if isinstance(outcome, bool) or not isinstance(outcome, int) or outcome not in (0, 1):
            raise ValueError(f"{match_id} outcome_over_2_5 must be binary 0 or 1")
        normalized.append((probability, int(outcome)))

    bins = []
    weighted_error = 0.0
    max_error = 0.0
    n = len(normalized)
    for index in range(bin_count):
        lower = index / bin_count
        upper = (index + 1) / bin_count
        members = [
            (probability, outcome)
            for probability, outcome in normalized
            if lower <= probability < upper or (index == bin_count - 1 and probability == 1.0)
        ]
        if not members:
            continue
        count = len(members)
        mean_probability = sum(item[0] for item in members) / count
        successes = sum(item[1] for item in members)
        observed = successes / count
        gap = abs(mean_probability - observed)
        low, high = _wilson_interval(successes, count)
        weighted_error += count / n * gap
        max_error = max(max_error, gap)
        bins.append({
            "lower_bound": lower,
            "upper_bound": upper,
            "count": count,
            "mean_predicted_probability": mean_probability,
            "observed_frequency": observed,
            "absolute_calibration_gap": gap,
            "observed_frequency_wilson_95": {"lower": low, "upper": high},
        })

    return {
        "schema": "omegaplus-dixon-coles-reliability-v1",
        "market_id": "over_2_5",
        "source_evaluation_fingerprint": evaluation.get("evidence_fingerprint"),
        "sample_size": n,
        "bin_count": bin_count,
        "expected_calibration_error": weighted_error,
        "maximum_calibration_error": max_error,
        "bins": bins,
        "uncertainty_method": "wilson_score_interval_95_percent",
        "status": "descriptive_validation_diagnostics_only",
        "promotion_eligible": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "Wilson intervals quantify bin outcome-frequency uncertainty, not uncertainty in model parameters.",
            "ECE and MCE depend on binning and sample composition and are descriptive only.",
            "No formal calibration hypothesis test, bootstrap, model selection, or promotion decision is performed.",
            "The final test partition is not accepted or accessed.",
        ],
    }
