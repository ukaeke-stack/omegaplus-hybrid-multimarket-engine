"""Deterministic paired Brier evaluation for binary Over 2.5 candidates.

Consumes one settled target and paired probabilities per fixture. This module
calculates metrics from rows; it does not fetch data, authenticate sources,
train models, or authorize forecasting.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json
import math
import random

_SCHEMA = "omegaplus-paired-brier-evaluation-v1"


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _probability(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite probability")
    value = float(value)
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError(f"{field} must be a finite probability")
    return value


def _quantile(values, probability):
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def evaluate_paired_brier(
    rows: Sequence[Mapping],
    *,
    minimum_sample_size: int = 100,
    bootstrap_replicates: int = 10000,
    permutation_replicates: int = 20000,
) -> dict:
    """Calculate paired Brier improvement, percentile CI, and one-sided sign-flip p-value.

    Positive improvement means the candidate has lower Brier loss. Resampling
    is deterministic for identical canonical input rows.
    """
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
        raise ValueError("rows must be a non-empty sequence")
    if isinstance(minimum_sample_size, bool) or not isinstance(minimum_sample_size, int) or minimum_sample_size < 2:
        raise ValueError("minimum_sample_size must be an integer of at least two")
    for name, count in (("bootstrap_replicates", bootstrap_replicates),
                        ("permutation_replicates", permutation_replicates)):
        if isinstance(count, bool) or not isinstance(count, int) or count < 1000:
            raise ValueError(f"{name} must be an integer of at least 1000")

    normalized = []
    seen = set()
    for index, raw in enumerate(rows):
        if not isinstance(raw, Mapping) or set(raw) != {
            "fixture_id", "target_over_2_5", "baseline_probability", "candidate_probability"
        }:
            raise ValueError(f"row {index} does not match the exact paired-evaluation schema")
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
            "baseline_probability": _probability(raw["baseline_probability"], f"rows[{index}].baseline_probability"),
            "candidate_probability": _probability(raw["candidate_probability"], f"rows[{index}].candidate_probability"),
        })

    normalized.sort(key=lambda row: row["fixture_id"])
    n = len(normalized)
    if n < minimum_sample_size:
        raise ValueError("paired sample is below minimum_sample_size")
    if len({row["target_over_2_5"] for row in normalized}) != 2:
        raise ValueError("evaluation sample must contain both target classes")

    improvements = []
    baseline_losses = []
    candidate_losses = []
    for row in normalized:
        target = row["target_over_2_5"]
        baseline_loss = (row["baseline_probability"] - target) ** 2
        candidate_loss = (row["candidate_probability"] - target) ** 2
        baseline_losses.append(baseline_loss)
        candidate_losses.append(candidate_loss)
        improvements.append(baseline_loss - candidate_loss)

    observed = sum(improvements) / n
    payload = {"schema": _SCHEMA, "rows": normalized}
    input_fingerprint = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    rng = random.Random(int(input_fingerprint[:16], 16))

    bootstrap_means = []
    for _ in range(bootstrap_replicates):
        bootstrap_means.append(sum(improvements[rng.randrange(n)] for _ in range(n)) / n)
    ci_lower = _quantile(bootstrap_means, 0.025)
    ci_upper = _quantile(bootstrap_means, 0.975)

    extreme = 0
    for _ in range(permutation_replicates):
        permuted = sum(value if rng.getrandbits(1) else -value for value in improvements) / n
        if permuted >= observed:
            extreme += 1
    p_value = (extreme + 1) / (permutation_replicates + 1)

    report = {
        "report_schema": "omegaplus-paired-brier-report-v1",
        "input_fingerprint": input_fingerprint,
        "sample_size": n,
        "baseline_brier": sum(baseline_losses) / n,
        "candidate_brier": sum(candidate_losses) / n,
        "candidate_brier_improvement": observed,
        "paired_bootstrap_95pct_ci": {"lower": ci_lower, "upper": ci_upper},
        "paired_sign_flip_one_sided_p_value": p_value,
        "bootstrap_replicates": bootstrap_replicates,
        "permutation_replicates": permutation_replicates,
        "resampling_seed": input_fingerprint[:16],
        "calibration_assessed": False,
        "research_only": True,
        "forecasting_authorized": False,
        "production_authorized": False,
    }
    report_fingerprint = hashlib.sha256(_canonical(report).encode("utf-8")).hexdigest()
    return {**report, "report_fingerprint": report_fingerprint}
