"""Monte Carlo diagnostics for clustered Over 2.5 inference procedures.

This is a method-calibration simulator, not a model evaluation. It generates
synthetic paired per-fixture Brier improvements with exchangeable cluster
effects, then measures type-I error, interval coverage, and power.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from collections.abc import Sequence


_SCHEMA = "omegaplus-inference-calibration-v1"


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _quantile(values, probability):
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] * (upper - position) + ordered[upper] * (position - lower)


def simulate_cluster_inference_calibration(
    *,
    repetitions: int = 500,
    cluster_count: int = 30,
    mean_cluster_size: int = 8,
    size_imbalance: float = 0.0,
    within_cluster_sd: float = 0.08,
    cluster_sd: float = 0.04,
    true_improvement: float = 0.0,
    bootstrap_iterations: int = 1000,
    permutation_iterations: int = 1000,
    seed: int = 20261217,
) -> dict:
    """Estimate operating characteristics under a declared synthetic DGP.

    The target is the fixture-weighted mean improvement. Clusters are sampled
    exchangeably; a shared cluster shock induces within-cluster dependence.
    The sign-flip test additionally relies on symmetric cluster contributions.
    """
    integer_fields = {
        "repetitions": repetitions,
        "cluster_count": cluster_count,
        "mean_cluster_size": mean_cluster_size,
        "bootstrap_iterations": bootstrap_iterations,
        "permutation_iterations": permutation_iterations,
        "seed": seed,
    }
    for name, value in integer_fields.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < (0 if name == "seed" else 1):
            raise ValueError(f"{name} must be a valid integer")
    if cluster_count < 2 or mean_cluster_size < 1:
        raise ValueError("at least two clusters and one fixture per cluster are required")
    if bootstrap_iterations < 100 or permutation_iterations < 100:
        raise ValueError("simulation bootstrap and permutation iterations must be at least 100")
    for name, value in (("size_imbalance", size_imbalance),
                        ("within_cluster_sd", within_cluster_sd),
                        ("cluster_sd", cluster_sd),
                        ("true_improvement", true_improvement)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError(f"{name} must be finite")
    if size_imbalance < 0 or size_imbalance > 3:
        raise ValueError("size_imbalance must be between 0 and 3")
    if within_cluster_sd < 0 or cluster_sd < 0:
        raise ValueError("standard deviations must be non-negative")

    rng = random.Random(seed)
    rejected = 0
    covered = 0
    interval_widths = []
    observed_effects = []
    for _ in range(repetitions):
        groups = []
        for _cluster in range(cluster_count):
            multiplier = math.exp(rng.uniform(-size_imbalance, size_imbalance))
            size = max(1, round(mean_cluster_size * multiplier))
            shared = rng.gauss(0.0, cluster_sd)
            groups.append([
                true_improvement + shared + rng.gauss(0.0, within_cluster_sd)
                for _ in range(size)
            ])
        total_n = sum(map(len, groups))
        estimate = math.fsum(math.fsum(group) for group in groups) / total_n
        observed_effects.append(estimate)

        boot = []
        for _ in range(bootstrap_iterations):
            sampled = [groups[rng.randrange(cluster_count)] for _ in range(cluster_count)]
            numerator = math.fsum(value for group in sampled for value in group)
            denominator = sum(map(len, sampled))
            boot.append(numerator / denominator)
        lower, upper = _quantile(boot, 0.05), _quantile(boot, 0.95)
        interval_widths.append(upper - lower)
        covered += int(lower <= true_improvement <= upper)

        sums = [math.fsum(group) for group in groups]
        extreme = 0
        for _ in range(permutation_iterations):
            permuted = math.fsum(value if rng.getrandbits(1) else -value for value in sums) / total_n
            extreme += int(permuted >= estimate - 1e-15)
        p_value = (extreme + 1) / (permutation_iterations + 1)
        rejected += int(p_value <= 0.05 and lower > 0)

    result = {
        "schema": _SCHEMA,
        "method": "cluster_percentile_bootstrap_plus_cluster_sign_flip",
        "data_generating_process": "exchangeable_clusters_with_shared_gaussian_shock_and_unequal_sizes",
        "repetitions": repetitions,
        "cluster_count": cluster_count,
        "mean_cluster_size": mean_cluster_size,
        "size_imbalance": float(size_imbalance),
        "within_cluster_sd": float(within_cluster_sd),
        "cluster_sd": float(cluster_sd),
        "true_improvement": float(true_improvement),
        "bootstrap_iterations": bootstrap_iterations,
        "permutation_iterations": permutation_iterations,
        "seed": seed,
        "empirical_rejection_rate": rejected / repetitions,
        "empirical_interval_coverage": covered / repetitions,
        "mean_interval_width": math.fsum(interval_widths) / repetitions,
        "mean_estimated_improvement": math.fsum(observed_effects) / repetitions,
        "nominal_one_sided_alpha": 0.05,
        "nominal_two_sided_interval_coverage": 0.90,
        "research_only": True,
        "model_performance_evidence": False,
        "limitations": [
            "Synthetic operating characteristics do not establish validity on real football data.",
            "The simulator assumes exchangeable clusters and a Gaussian shared-shock data-generating process.",
            "The sign-flip test requires symmetric cluster-level null contributions; this is not guaranteed by pairing.",
            "The reported rejection rate combines the one-sided sign-flip test and a positive lower bootstrap bound.",
            "A single parameter configuration is not a comprehensive calibration study."
        ],
    }
    result["report_fingerprint"] = hashlib.sha256(_canonical(result).encode()).hexdigest()
    return result
