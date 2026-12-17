"""Scenario-grid stress diagnostics for clustered inference calibration.

The grid wraps MODEL-32's declared Gaussian exchangeable-cluster simulator.
It reports Monte Carlo uncertainty around empirical rejection and coverage
rates; it does not establish validity beyond the simulated assumptions.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence

from omegaplus_engine.learning.inference_calibration import (
    simulate_cluster_inference_calibration,
)


_SCHEMA = "omegaplus-calibration-stress-grid-v1"
_ALLOWED_SCENARIO_FIELDS = {
    "cluster_count",
    "mean_cluster_size",
    "size_imbalance",
    "within_cluster_sd",
    "cluster_sd",
    "cluster_shock_distribution",
    "student_t_degrees_freedom",
    "true_improvement",
}


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _wilson_interval(successes: int, trials: int, z: float = 1.959963984540054) -> list[float]:
    """Two-sided 95% Wilson score interval for a Monte Carlo proportion."""
    if isinstance(successes, bool) or not isinstance(successes, int):
        raise ValueError("successes must be an integer")
    if isinstance(trials, bool) or not isinstance(trials, int) or trials < 1:
        raise ValueError("trials must be a positive integer")
    if successes < 0 or successes > trials:
        raise ValueError("successes must be between zero and trials")
    proportion = successes / trials
    z2 = z * z
    denominator = 1.0 + z2 / trials
    center = (proportion + z2 / (2.0 * trials)) / denominator
    radius = z * math.sqrt(
        proportion * (1.0 - proportion) / trials + z2 / (4.0 * trials * trials)
    ) / denominator
    lower = 0.0 if successes == 0 else max(0.0, center - radius)
    upper = 1.0 if successes == trials else min(1.0, center + radius)
    return [lower, upper]


def run_calibration_stress_grid(
    scenarios: Sequence[Mapping[str, object]],
    *,
    repetitions: int = 500,
    bootstrap_iterations: int = 1000,
    permutation_iterations: int = 1000,
    seed: int = 20261218,
) -> dict:
    """Run named null/power/dependence scenarios with MC uncertainty.

    Each scenario may override only MODEL-32's DGP parameters. Every scenario
    uses an independent deterministic seed derived from the base seed and its
    position in the supplied sequence.
    """
    if isinstance(scenarios, (str, bytes)) or not isinstance(scenarios, Sequence) or not scenarios:
        raise ValueError("scenarios must be a non-empty sequence")
    if isinstance(repetitions, bool) or not isinstance(repetitions, int) or repetitions < 1:
        raise ValueError("repetitions must be a positive integer")
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("seed must be a non-negative integer")

    names: set[str] = set()
    results = []
    for index, scenario in enumerate(scenarios):
        if not isinstance(scenario, Mapping):
            raise ValueError(f"scenario {index} must be a mapping")
        name = scenario.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"scenario {index} requires a non-empty name")
        if name in names:
            raise ValueError(f"duplicate scenario name: {name}")
        names.add(name)
        unknown = set(scenario) - _ALLOWED_SCENARIO_FIELDS - {"name"}
        if unknown:
            raise ValueError(f"scenario {name} has unsupported fields: {sorted(unknown)}")

        kwargs = {key: value for key, value in scenario.items() if key != "name"}
        report = simulate_cluster_inference_calibration(
            repetitions=repetitions,
            bootstrap_iterations=bootstrap_iterations,
            permutation_iterations=permutation_iterations,
            seed=seed + index,
            **kwargs,
        )
        rejection = report["empirical_sign_flip_rejection_rate"]
        joint_rejection = report["empirical_joint_rejection_rate"]
        coverage = report["empirical_interval_coverage"]
        rejection_count = round(rejection * repetitions)
        joint_rejection_count = round(joint_rejection * repetitions)
        coverage_count = round(coverage * repetitions)
        results.append({
            "name": name,
            "scenario": dict(scenario),
            "seed": seed + index,
            "empirical_sign_flip_rejection_rate": rejection,
            "sign_flip_rejection_rate_mcse": math.sqrt(rejection * (1.0 - rejection) / repetitions),
            "sign_flip_rejection_rate_mc_95_interval": _wilson_interval(rejection_count, repetitions),
            "empirical_joint_rejection_rate": joint_rejection,
            "joint_rejection_rate_mcse": math.sqrt(joint_rejection * (1.0 - joint_rejection) / repetitions),
            "joint_rejection_rate_mc_95_interval": _wilson_interval(joint_rejection_count, repetitions),
            "empirical_interval_coverage": coverage,
            "coverage_rate_mcse": math.sqrt(coverage * (1.0 - coverage) / repetitions),
            "coverage_rate_mc_95_interval": _wilson_interval(coverage_count, repetitions),
            "mean_interval_width": report["mean_interval_width"],
            "mean_estimated_improvement": report["mean_estimated_improvement"],
            "underlying_report_fingerprint": report["report_fingerprint"],
            "data_generating_process": report["data_generating_process"],
            "research_only": True,
            "model_performance_evidence": False,
        })

    result = {
        "schema": _SCHEMA,
        "method": "named_scenario_grid_with_wilson_monte_carlo_intervals",
        "repetitions_per_scenario": repetitions,
        "bootstrap_iterations": bootstrap_iterations,
        "permutation_iterations": permutation_iterations,
        "base_seed": seed,
        "scenario_count": len(results),
        "results": results,
        "research_only": True,
        "model_performance_evidence": False,
        "limitations": [
            "Monte Carlo intervals quantify simulation noise, not uncertainty about real-world validity.",
            "Every scenario inherits MODEL-32's exchangeable-cluster assumption; shock distributions are synthetic stress settings.",
            "Wilson intervals are descriptive Monte Carlo intervals and do not correct misspecified inference procedures.",
            "Standalone sign-flip rejection and the joint sign-flip-plus-bootstrap gate are reported separately.",
            "Scenario selection and parameter values must be preregistered; this tool does not enforce preregistration.",
        ],
    }
    result["report_fingerprint"] = hashlib.sha256(_canonical(result).encode()).hexdigest()
    return result
