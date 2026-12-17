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



def _unbalanced_labels(rng: random.Random, observation_count: int, cluster_count: int, prefix: str) -> list[str]:
    """Create skewed cluster sizes while ensuring every cluster is represented."""
    labels = [f"{prefix}-{i}" for i in range(cluster_count)]
    labels.extend(
        f"{prefix}-{rng.randrange(cluster_count)}"
        for _ in range(observation_count - cluster_count)
    )
    rng.shuffle(labels)
    return labels


def run_unbalanced_temporal_coverage_stress(
    *,
    repetitions: int = 100,
    observations: int = 1050,
    clusters_per_dimension: int = 35,
    time_block_size: int = 30,
    team_effect_sd: float = 0.8,
    competition_effect_sd: float = 0.6,
    time_effect_sd: float = 0.5,
    innovation_sd: float = 1.0,
    temporal_ar1_rho: float = 0.35,
    confidence_level: float = 0.95,
    seed: int = 20261218,
) -> dict:
    """Stress asymptotic intervals under unbalanced crossed labels and AR(1) noise.

    Team and competition labels have deliberately unbalanced sizes. Time is
    represented by contiguous blocks, while observation-level innovations
    follow an AR(1) process. This is a synthetic stress design only.
    """
    if isinstance(repetitions, bool) or not isinstance(repetitions, int) or repetitions < 1:
        raise ValueError("repetitions must be a positive integer")
    if isinstance(observations, bool) or not isinstance(observations, int) or observations < 1:
        raise ValueError("observations must be a positive integer")
    if isinstance(clusters_per_dimension, bool) or not isinstance(clusters_per_dimension, int) or clusters_per_dimension < 30:
        raise ValueError("clusters_per_dimension must be an integer of at least 30")
    if isinstance(time_block_size, bool) or not isinstance(time_block_size, int) or time_block_size < 1:
        raise ValueError("time_block_size must be a positive integer")
    if observations < clusters_per_dimension or observations // time_block_size < 30:
        raise ValueError("design must represent every cluster and at least 30 time blocks")
    for name, value in (
        ("team_effect_sd", team_effect_sd),
        ("competition_effect_sd", competition_effect_sd),
        ("time_effect_sd", time_effect_sd),
        ("innovation_sd", innovation_sd),
        ("temporal_ar1_rho", temporal_ar1_rho),
        ("confidence_level", confidence_level),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError(f"{name} must be finite numeric")
    if min(team_effect_sd, competition_effect_sd, time_effect_sd, innovation_sd) < 0:
        raise ValueError("standard deviations cannot be negative")
    if not -0.95 < temporal_ar1_rho < 0.95:
        raise ValueError("temporal_ar1_rho must be between -0.95 and 0.95")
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
        time_count = observations // time_block_size
        time_effects = [rng.gauss(0.0, time_effect_sd) for _ in range(time_count)]
        team_labels = _unbalanced_labels(rng, observations, clusters_per_dimension, "team")
        competition_labels = _unbalanced_labels(rng, observations, clusters_per_dimension, "competition")
        values = []
        previous_innovation = 0.0
        for index in range(observations):
            team_index = int(team_labels[index].split("-")[1])
            competition_index = int(competition_labels[index].split("-")[1])
            block_index = index // time_block_size
            innovation = rng.gauss(0.0, innovation_sd)
            previous_innovation = (
                temporal_ar1_rho * previous_innovation
                + math.sqrt(1.0 - temporal_ar1_rho ** 2) * innovation
            )
            values.append(
                team_effects[team_index]
                + competition_effects[competition_index]
                + time_effects[block_index]
                + previous_innovation
            )
        time_labels = [f"time-{i // time_block_size}" for i in range(observations)]
        report = multiway_clustered_mean_inference(
            values,
            {
                "team": team_labels,
                "competition": competition_labels,
                "time_block": time_labels,
            },
            confidence_level=float(confidence_level),
            minimum_clusters_per_dimension=30,
        )
        interval = report["confidence_interval"]
        if interval is None:
            unavailable += 1
            continue
        widths.append(interval[1] - interval[0])
        if interval[0] <= 0.0 <= interval[1]:
            covered += 1

    available = repetitions - unavailable
    coverage = covered / available if available else None
    return {
        "schema": "omegaplus-unbalanced-temporal-coverage-stress-v1",
        "dgp": "unbalanced_three_way_additive_effects_with_ar1_innovations",
        "repetitions": repetitions,
        "observations": observations,
        "clusters_per_dimension": clusters_per_dimension,
        "time_block_size": time_block_size,
        "time_block_count": observations // time_block_size,
        "temporal_ar1_rho": float(temporal_ar1_rho),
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
            "Cluster sizes are unbalanced but labels are still single-membership per dimension.",
            "Temporal dependence is represented by AR(1) innovations and contiguous time blocks only.",
            "This design does not establish coverage under arbitrary shared-team graph dependence or real football schedules.",
            "The inference procedure remains asymptotic and has no validated multiway finite-sample correction.",
        ],
    }
