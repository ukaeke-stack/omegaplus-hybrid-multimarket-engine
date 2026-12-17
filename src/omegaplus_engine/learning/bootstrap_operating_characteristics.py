"""Monte Carlo operating-characteristic checks for clustered Over 2.5 inference.

This is a research diagnostic under an explicit Gaussian random-intercept
simulation. It does not estimate real-football calibration or prove that
observed dependency components are independent.
"""
from __future__ import annotations

import math
import random
from collections.abc import Sequence


def _quantile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return (
        ordered[lower] * (upper - position)
        + ordered[upper] * (position - lower)
    )


def simulate_cluster_bootstrap_operating_characteristics(
    cluster_sizes: Sequence[int],
    *,
    effect: float,
    cluster_standard_deviation: float,
    fixture_standard_deviation: float,
    repetitions: int = 200,
    bootstrap_iterations: int = 500,
    confidence_level: float = 0.90,
    seed: int = 33033,
) -> dict:
    """Estimate interval coverage and positive-detection rate in a stated model.

    Each cluster has a Gaussian random intercept and each fixture has
    independent Gaussian noise. Cluster sizes are fixed to the supplied
    profile. The percentile bootstrap resamples whole clusters and retains
    every fixture within each sampled cluster.

    The target parameter is the common fixture-level mean effect. A positive
    detection is recorded when the two-sided percentile interval is wholly
    above zero. Results are Monte Carlo diagnostics, not guarantees.
    """
    if (
        not isinstance(cluster_sizes, Sequence)
        or isinstance(cluster_sizes, (str, bytes))
        or len(cluster_sizes) < 20
    ):
        raise ValueError("cluster_sizes must contain at least 20 clusters")
    if any(
        isinstance(size, bool) or not isinstance(size, int) or size < 1
        for size in cluster_sizes
    ):
        raise ValueError("cluster sizes must be positive integers")
    for name, value in (
        ("effect", effect),
        ("cluster_standard_deviation", cluster_standard_deviation),
        ("fixture_standard_deviation", fixture_standard_deviation),
        ("confidence_level", confidence_level),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} must be numeric")
        if not math.isfinite(float(value)):
            raise ValueError(f"{name} must be finite")
    if cluster_standard_deviation < 0 or fixture_standard_deviation < 0:
        raise ValueError("standard deviations must be non-negative")
    if not 0 < confidence_level < 1:
        raise ValueError("confidence_level must be between zero and one")
    for name, value in (
        ("repetitions", repetitions),
        ("bootstrap_iterations", bootstrap_iterations),
        ("seed", seed),
    ):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name} must be an integer")
    if repetitions < 100 or bootstrap_iterations < 200 or seed < 0:
        raise ValueError("repetitions >= 100, bootstrap_iterations >= 200, and seed >= 0 are required")

    rng = random.Random(seed)
    cluster_count = len(cluster_sizes)
    tail = (1.0 - confidence_level) / 2.0
    covered = 0
    positive_detections = 0

    for _ in range(repetitions):
        clusters: list[list[float]] = []
        for size in cluster_sizes:
            shared_shock = rng.gauss(0.0, cluster_standard_deviation)
            clusters.append([
                effect + shared_shock + rng.gauss(0.0, fixture_standard_deviation)
                for _ in range(size)
            ])

        total_fixtures = sum(map(len, clusters))
        estimate = math.fsum(math.fsum(cluster) for cluster in clusters) / total_fixtures
        bootstrap_estimates = []
        for _ in range(bootstrap_iterations):
            sampled = [clusters[rng.randrange(cluster_count)] for _ in range(cluster_count)]
            denominator = sum(map(len, sampled))
            numerator = math.fsum(math.fsum(cluster) for cluster in sampled)
            bootstrap_estimates.append(numerator / denominator)

        lower = _quantile(bootstrap_estimates, tail)
        upper = _quantile(bootstrap_estimates, 1.0 - tail)
        covered += int(lower <= effect <= upper)
        positive_detections += int(lower > 0.0)

    return {
        "schema": "omegaplus-model-33-bootstrap-operating-characteristics-v1",
        "method": "gaussian_cluster_random_intercept_percentile_bootstrap",
        "cluster_count": cluster_count,
        "fixture_count": sum(cluster_sizes),
        "cluster_size_min": min(cluster_sizes),
        "cluster_size_max": max(cluster_sizes),
        "effect": float(effect),
        "cluster_standard_deviation": float(cluster_standard_deviation),
        "fixture_standard_deviation": float(fixture_standard_deviation),
        "confidence_level": float(confidence_level),
        "repetitions": repetitions,
        "bootstrap_iterations": bootstrap_iterations,
        "coverage_rate": covered / repetitions,
        "positive_detection_rate": positive_detections / repetitions,
        "seed": seed,
        "research_only": True,
        "real_data_validation": False,
        "champion_selection_authorized": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "The simulation assumes independent Gaussian cluster random intercepts and independent within-cluster noise.",
            "Cluster sizes are fixed to the supplied profile; informative cluster size and changing cluster populations are not modelled.",
            "Coverage and detection rates have Monte Carlo error and depend on the selected simulation parameters.",
            "The simulation does not validate the independence or provenance of real dependency components.",
            "Synthetic operating characteristics are not evidence of real-world football predictive superiority.",
        ],
    }
