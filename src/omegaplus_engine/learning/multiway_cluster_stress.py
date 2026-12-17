"""Synthetic crossed-cluster coverage diagnostics for MODEL-34.

The generator uses a balanced two-way additive random-effects design:
Y_ij = mean + A_i + B_j + E_ij. This is a controlled stress DGP, not
football data and not evidence that the design captures real match dependence.
"""
from __future__ import annotations

import math
import random
from statistics import NormalDist

from .multiway_cluster_variance import multiway_clustered_mean_inference


def _wilson_interval(successes: int, trials: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if isinstance(successes, bool) or not isinstance(successes, int) or successes < 0:
        raise ValueError("successes must be a non-negative integer")
    if isinstance(trials, bool) or not isinstance(trials, int) or trials < 1 or successes > trials:
        raise ValueError("trials must be positive and at least successes")
    if successes == trials:
        return (1.0 - z * z / (trials + z * z), 1.0)
    rate = successes / trials
    denominator = 1.0 + z * z / trials
    center = (rate + z * z / (2.0 * trials)) / denominator
    half = z * math.sqrt(rate * (1.0 - rate) / trials + z * z / (4.0 * trials * trials)) / denominator
    return max(0.0, center - half), min(1.0, center + half)


def run_multiway_coverage_stress(
    *,
    repetitions: int = 100,
    clusters_per_dimension: int = 40,
    mean: float = 0.0,
    team_effect_sd: float = 1.0,
    competition_effect_sd: float = 0.7,
    cell_noise_sd: float = 1.0,
    confidence_level: float = 0.95,
    seed: int = 20261217,
) -> dict:
    """Estimate interval coverage under a balanced two-way crossed DGP."""
    if isinstance(repetitions, bool) or not isinstance(repetitions, int) or repetitions < 1:
        raise ValueError("repetitions must be a positive integer")
    if isinstance(clusters_per_dimension, bool) or not isinstance(clusters_per_dimension, int) or clusters_per_dimension < 30:
        raise ValueError("clusters_per_dimension must be an integer of at least 30")
    for name, value in (
        ("mean", mean),
        ("team_effect_sd", team_effect_sd),
        ("competition_effect_sd", competition_effect_sd),
        ("cell_noise_sd", cell_noise_sd),
        ("confidence_level", confidence_level),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError(f"{name} must be finite numeric")
    if min(team_effect_sd, competition_effect_sd, cell_noise_sd) < 0:
        raise ValueError("standard deviations cannot be negative")
    if not 0 < confidence_level < 1:
        raise ValueError("confidence_level must be between zero and one")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")

    rng = random.Random(seed)
    covered = 0
    unavailable = 0
    widths = []
    for _ in range(repetitions):
        team_effects = [rng.gauss(0.0, team_effect_sd) for _ in range(clusters_per_dimension)]
        competition_effects = [rng.gauss(0.0, competition_effect_sd) for _ in range(clusters_per_dimension)]
        values = []
        team_labels = []
        competition_labels = []
        for i in range(clusters_per_dimension):
            for j in range(clusters_per_dimension):
                values.append(
                    float(mean) + team_effects[i] + competition_effects[j]
                    + rng.gauss(0.0, cell_noise_sd)
                )
                team_labels.append(f"team-{i}")
                competition_labels.append(f"competition-{j}")
        report = multiway_clustered_mean_inference(
            values,
            {"team": team_labels, "competition": competition_labels},
            confidence_level=float(confidence_level),
            minimum_clusters_per_dimension=30,
        )
        interval = report["confidence_interval"]
        if interval is None:
            unavailable += 1
            continue
        widths.append(interval[1] - interval[0])
        if interval[0] <= float(mean) <= interval[1]:
            covered += 1

    available = repetitions - unavailable
    coverage = covered / available if available else None
    return {
        "schema": "omegaplus-multiway-coverage-stress-v1",
        "dgp": "balanced_two_way_additive_random_effects",
        "repetitions": repetitions,
        "clusters_per_dimension": clusters_per_dimension,
        "observations_per_repetition": clusters_per_dimension ** 2,
        "true_mean": float(mean),
        "team_effect_sd": float(team_effect_sd),
        "competition_effect_sd": float(competition_effect_sd),
        "cell_noise_sd": float(cell_noise_sd),
        "confidence_level": float(confidence_level),
        "interval_coverage": coverage,
        "coverage_mcse": math.sqrt(coverage * (1.0 - coverage) / available) if available and coverage is not None else None,
        "coverage_mc_95_wilson_interval": list(_wilson_interval(covered, available)) if available else None,
        "mean_interval_width": math.fsum(widths) / len(widths) if widths else None,
        "inference_unavailable_repetitions": unavailable,
        "seed": seed,
        "research_only": True,
        "synthetic_data_only": True,
        "model_performance_evidence": False,
        "limitations": [
            "Only balanced two-way additive random-effects dependence is simulated.",
            "The DGP does not represent transitive shared-team, competition-season, or temporal graph dependence.",
            "Coverage is a Monte Carlo diagnostic for this specified DGP, not a guarantee for real football data.",
            "The asymptotic interval has no finite-sample degrees-of-freedom correction.",
        ],
    }
