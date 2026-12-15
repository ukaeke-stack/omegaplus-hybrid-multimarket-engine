"""Paired uncertainty analysis for MODEL-08 validation score differences.

Positive improvement means the candidate's loss is lower than the rho=0
baseline. Results are inferential diagnostics only and never authorize model
promotion, forecasting, or production.
"""
from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence
from typing import Any


def _finite_nonnegative(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be numeric")
    result = float(value)
    if not math.isfinite(result) or result < 0:
        raise ValueError(f"{field} must be finite and non-negative")
    return result


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def _paired_metrics(
    evaluation: Mapping[str, Any],
    *,
    minimum_sample_size: int,
) -> dict[str, list[float]]:
    if not isinstance(evaluation, Mapping):
        raise ValueError("evaluation must be a MODEL-08 mapping")
    if evaluation.get("status") != "validation_evaluation_only":
        raise ValueError("evaluation must have validation_evaluation_only status")
    if evaluation.get("market_id") != "over_2_5":
        raise ValueError("paired comparison is restricted to Over 2.5")
    if evaluation.get("promotion_eligible") is not False or evaluation.get("test_partition_accessed") is not False:
        raise ValueError("evaluation has invalid downstream or test-partition boundary flags")
    rows = evaluation.get("scored_rows")
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
        raise ValueError("evaluation must contain scored_rows")
    if len(rows) < minimum_sample_size:
        raise ValueError("validation set is below minimum_sample_size")

    seen: set[str] = set()
    improvements = {"brier": [], "log_loss": []}
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"scored_rows[{index}] must be a mapping")
        match_id = row.get("match_id")
        if not isinstance(match_id, str) or not match_id.strip() or match_id in seen:
            raise ValueError("scored_rows must contain unique non-empty match IDs")
        seen.add(match_id)
        for metric, candidate_key, baseline_key in (
            ("brier", "candidate_brier", "baseline_brier"),
            ("log_loss", "candidate_log_loss", "baseline_log_loss"),
        ):
            candidate = _finite_nonnegative(row.get(candidate_key), f"{match_id}.{candidate_key}")
            baseline = _finite_nonnegative(row.get(baseline_key), f"{match_id}.{baseline_key}")
            # Positive values represent baseline loss minus candidate loss.
            improvements[metric].append(baseline - candidate)
    return improvements


def compare_dixon_coles_validation(
    evaluation: Mapping[str, Any],
    *,
    minimum_sample_size: int = 100,
    bootstrap_resamples: int = 5000,
    permutation_resamples: int = 10000,
    confidence_level: float = 0.95,
    random_seed: int = 20261215,
) -> dict[str, Any]:
    """Estimate paired loss improvements with bootstrap intervals and sign-flip tests.

    The bootstrap resamples match-level paired loss differences. The two-sided
    sign-flip permutation test assesses a zero-centered paired-difference null;
    it is a diagnostic, not a causal claim or promotion rule.
    """
    if isinstance(minimum_sample_size, bool) or not isinstance(minimum_sample_size, int) or minimum_sample_size < 2:
        raise ValueError("minimum_sample_size must be an integer >= 2")
    if isinstance(bootstrap_resamples, bool) or not isinstance(bootstrap_resamples, int) or bootstrap_resamples < 100:
        raise ValueError("bootstrap_resamples must be an integer >= 100")
    if isinstance(permutation_resamples, bool) or not isinstance(permutation_resamples, int) or permutation_resamples < 100:
        raise ValueError("permutation_resamples must be an integer >= 100")
    if isinstance(random_seed, bool) or not isinstance(random_seed, int):
        raise ValueError("random_seed must be an integer")
    if isinstance(confidence_level, bool) or not isinstance(confidence_level, (int, float)):
        raise ValueError("confidence_level must be numeric")
    confidence_level = float(confidence_level)
    if not math.isfinite(confidence_level) or not 0.5 < confidence_level < 1.0:
        raise ValueError("confidence_level must be in (0.5, 1.0)")

    improvements = _paired_metrics(evaluation, minimum_sample_size=minimum_sample_size)
    rng = random.Random(random_seed)
    alpha = 1.0 - confidence_level
    metrics = {}
    n = len(improvements["brier"])
    for metric, differences in improvements.items():
        observed = sum(differences) / n
        bootstrap_means = [
            sum(differences[rng.randrange(n)] for _ in range(n)) / n
            for _ in range(bootstrap_resamples)
        ]
        lower = _percentile(bootstrap_means, alpha / 2.0)
        upper = _percentile(bootstrap_means, 1.0 - alpha / 2.0)

        extreme = 0
        for _ in range(permutation_resamples):
            permuted = sum(value if rng.getrandbits(1) else -value for value in differences) / n
            if abs(permuted) >= abs(observed) - 1e-15:
                extreme += 1
        p_value = (extreme + 1) / (permutation_resamples + 1)
        metrics[metric] = {
            "mean_loss_reduction": observed,
            "bootstrap_confidence_interval": {
                "level": confidence_level,
                "lower": lower,
                "upper": upper,
                "method": "paired_percentile_bootstrap",
            },
            "paired_sign_flip_permutation": {
                "two_sided_p_value": p_value,
                "resamples": permutation_resamples,
                "method": "paired_sign_flip_monte_carlo",
            },
            "candidate_better_match_fraction": sum(value > 0 for value in differences) / n,
            "ties_fraction": sum(value == 0 for value in differences) / n,
        }

    return {
        "schema": "omegaplus-dixon-coles-paired-comparison-v1",
        "market_id": "over_2_5",
        "source_evaluation_fingerprint": evaluation.get("evidence_fingerprint"),
        "sample_size": n,
        "metrics": metrics,
        "random_seed": random_seed,
        "status": "validation_inference_diagnostics_only",
        "test_partition_accessed": False,
        "promotion_eligible": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "Bootstrap intervals quantify sampling uncertainty in paired validation losses, not parameter uncertainty.",
            "The sign-flip test relies on exchangeability/symmetry assumptions for paired differences and is not a causal test.",
            "The comparison isolates fitted rho against rho=0 using identical externally supplied expected-goals rates.",
            "No bookmaker benchmark, untouched test-set evaluation, model selection, or promotion decision is performed.",
        ],
    }
