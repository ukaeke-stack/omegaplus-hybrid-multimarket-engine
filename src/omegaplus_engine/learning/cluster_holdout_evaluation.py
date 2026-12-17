"""Cluster-aware paired holdout evaluation for Over 2.5 forecasts.

Cluster labels are caller-supplied and must represent independent sampling
units (for example, predeclared competition-season blocks). This module cannot
establish that the chosen clusters are genuinely independent.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json
import math
import random

from .dataset_provenance import verify_dataset_manifest
from .dependency_components import build_dependency_components

_SCHEMA = "omegaplus-cluster-holdout-evaluation-v1"
_METHOD = "paired_cluster_bootstrap_and_cluster_sign_flip_v1"


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _fingerprint(value, field):
    if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError(f"{field} must be a lowercase SHA-256 fingerprint")
    return value


def _probability(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{field} must be a finite probability")
    value = float(value)
    if not 0 <= value <= 1:
        raise ValueError(f"{field} must be between zero and one")
    return value


def _quantile(values, p):
    ordered = sorted(values)
    pos = (len(ordered) - 1) * p
    lo, hi = math.floor(pos), math.ceil(pos)
    return ordered[lo] if lo == hi else ordered[lo] * (hi - pos) + ordered[hi] * (pos - lo)


def evaluate_clustered_over25_holdout(
    holdout_manifest: Mapping,
    predictions: Sequence[Mapping],
    cluster_assignments: Mapping | None = None,
    *,
    preregistration_fingerprint: str,
    baseline_model_fingerprint: str,
    candidate_model_fingerprint: str,
    minimum_sample_size: int = 100,
    minimum_cluster_count: int = 20,
    bootstrap_iterations: int = 10000,
    permutation_iterations: int = 20000,
    dependency_fixtures: Sequence[Mapping] | None = None,
) -> dict:
    """Evaluate paired Brier improvement while resampling/sign-flipping clusters."""
    if not isinstance(holdout_manifest, Mapping) or not verify_dataset_manifest(holdout_manifest):
        raise ValueError("holdout manifest is invalid")
    metadata = holdout_manifest["metadata"]
    if metadata["dataset_role"] != "holdout" or metadata["label_schema"] != "full_time_goals_v1":
        raise ValueError("a full_time_goals_v1 holdout manifest is required")
    preregistration_fingerprint = _fingerprint(preregistration_fingerprint, "preregistration_fingerprint")
    baseline_model_fingerprint = _fingerprint(baseline_model_fingerprint, "baseline_model_fingerprint")
    candidate_model_fingerprint = _fingerprint(candidate_model_fingerprint, "candidate_model_fingerprint")
    if baseline_model_fingerprint == candidate_model_fingerprint:
        raise ValueError("baseline and candidate model fingerprints must differ")
    for field, value in (
        ("minimum_sample_size", minimum_sample_size),
        ("minimum_cluster_count", minimum_cluster_count),
        ("bootstrap_iterations", bootstrap_iterations),
        ("permutation_iterations", permutation_iterations),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{field} must be a positive integer")
    if bootstrap_iterations < 1000 or permutation_iterations < 1000:
        raise ValueError("bootstrap and permutation iterations must each be at least 1000")
    if not isinstance(predictions, Sequence) or isinstance(predictions, (str, bytes)):
        raise ValueError("predictions must be a sequence")
    if dependency_fixtures is not None:
        if cluster_assignments is not None:
            raise ValueError("provide dependency_fixtures or cluster_assignments, not both")
        dependency_manifest = build_dependency_components(dependency_fixtures)
        cluster_assignments = dependency_manifest["fixture_to_component"]
        dependency_fingerprint = dependency_manifest["manifest_fingerprint"]
        dependency_mode = "transitive_shared_team_competition_season_time_components"
    else:
        dependency_fingerprint = None
        dependency_mode = "caller_supplied_cluster_assignments"
    if not isinstance(cluster_assignments, Mapping):
        raise ValueError("cluster_assignments or dependency_fixtures are required")

    targets = {}
    for row in holdout_manifest["rows"]:
        goals = row["target"]
        if isinstance(goals, bool) or not isinstance(goals, (int, float)) or not math.isfinite(float(goals)) or goals < 0 or not float(goals).is_integer():
            raise ValueError(f"fixture {row['fixture_id']} target must be finite non-negative total goals")
        targets[row["fixture_id"]] = int(goals > 2)

    if set(cluster_assignments) != set(targets):
        raise ValueError("cluster assignment coverage must exactly match holdout fixtures")
    normalized_clusters = {}
    for fixture_id, cluster_id in cluster_assignments.items():
        if not isinstance(cluster_id, str) or not cluster_id.strip():
            raise ValueError(f"cluster for {fixture_id} must be a non-empty string")
        normalized_clusters[fixture_id] = cluster_id.strip()

    prediction_map = {}
    for index, row in enumerate(predictions):
        if not isinstance(row, Mapping) or set(row) != {"fixture_id", "baseline_probability", "candidate_probability"}:
            raise ValueError(f"prediction {index} does not match the exact prediction schema")
        fixture_id = row["fixture_id"]
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError(f"prediction {index} fixture_id must be non-empty")
        if fixture_id in prediction_map:
            raise ValueError(f"duplicate prediction for fixture {fixture_id}")
        prediction_map[fixture_id] = (
            _probability(row["baseline_probability"], f"{fixture_id}.baseline_probability"),
            _probability(row["candidate_probability"], f"{fixture_id}.candidate_probability"),
        )
    if set(prediction_map) != set(targets):
        raise ValueError("prediction fixture coverage must exactly match holdout fixtures")
    if len(targets) < minimum_sample_size:
        raise ValueError("holdout sample is below minimum_sample_size")

    grouped = {}
    for fixture_id in sorted(targets):
        base, candidate = prediction_map[fixture_id]
        outcome = targets[fixture_id]
        delta = (base - outcome) ** 2 - (candidate - outcome) ** 2
        grouped.setdefault(normalized_clusters[fixture_id], []).append(delta)
    cluster_ids = sorted(grouped)
    if len(cluster_ids) < minimum_cluster_count:
        raise ValueError("independent cluster count is below minimum_cluster_count")

    n = len(targets)
    cluster_sums = [math.fsum(grouped[c]) for c in cluster_ids]
    observed = math.fsum(cluster_sums) / n
    seed_payload = {
        "manifest": holdout_manifest["manifest_fingerprint"],
        "preregistration": preregistration_fingerprint,
        "baseline": baseline_model_fingerprint,
        "candidate": candidate_model_fingerprint,
        "clusters": {c: grouped[c] for c in cluster_ids},
        "dependency_components_fingerprint": dependency_fingerprint,
        "method": _METHOD,
        "bootstrap_iterations": bootstrap_iterations,
        "permutation_iterations": permutation_iterations,
    }
    seed = int(hashlib.sha256(_canonical(seed_payload).encode()).hexdigest()[:16], 16)
    rng = random.Random(seed)

    bootstrap_means = []
    cluster_count = len(cluster_ids)
    for _ in range(bootstrap_iterations):
        sampled = [cluster_ids[rng.randrange(cluster_count)] for _ in range(cluster_count)]
        numerator = math.fsum(value for cluster in sampled for value in grouped[cluster])
        denominator = sum(len(grouped[cluster]) for cluster in sampled)
        bootstrap_means.append(numerator / denominator)
    lower, upper = _quantile(bootstrap_means, 0.05), _quantile(bootstrap_means, 0.95)

    # One sign is randomized per cluster, not per fixture. This still requires
    # independent, sign-exchangeable cluster-level null contributions.
    extreme = 0
    for _ in range(permutation_iterations):
        randomized = math.fsum(
            total if rng.getrandbits(1) else -total for total in cluster_sums
        ) / n
        if randomized >= observed - 1e-15:
            extreme += 1
    p_value = (extreme + 1) / (permutation_iterations + 1)
    passed = observed > 0 and lower > 0 and p_value <= 0.05
    payload = {
        "schema": _SCHEMA,
        "method": _METHOD,
        "market": "over_2_5_full_time_goals",
        "metric": "brier_score_improvement",
        "holdout_manifest_fingerprint": holdout_manifest["manifest_fingerprint"],
        "preregistration_fingerprint": preregistration_fingerprint,
        "baseline_model_fingerprint": baseline_model_fingerprint,
        "candidate_model_fingerprint": candidate_model_fingerprint,
        "paired_sample_size": n,
        "cluster_count": cluster_count,
        "dependency_mode": dependency_mode,
        "dependency_components_fingerprint": dependency_fingerprint,
        "cluster_size_min": min(map(len, grouped.values())),
        "cluster_size_max": max(map(len, grouped.values())),
        "observed_improvement": observed,
        "confidence_level": 0.90,
        "cluster_bootstrap_interval_lower": lower,
        "cluster_bootstrap_interval_upper": upper,
        "cluster_sign_flip_p_value_one_sided": p_value,
        "bootstrap_iterations": bootstrap_iterations,
        "permutation_iterations": permutation_iterations,
        "random_seed_fingerprint": hashlib.sha256(str(seed).encode()).hexdigest(),
        "fixture_coverage_exact": True,
        "cluster_coverage_exact": True,
        "validation_passed": passed,
        "research_only": True,
        "champion_selection_authorized": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "Dependency keys or cluster assignments are caller-supplied and are not authenticated or validated as independent sampling units.",
            "The cluster bootstrap assumes clusters are sampled exchangeably from the target population.",
            "The one-sided cluster sign-flip test additionally assumes independent, sign-exchangeable cluster-level null contributions; it is not justified merely by pairing fixtures.",
            "Connected components group shared declared teams, competition-seasons, and time blocks transitively, but undeclared dependencies and shared shocks remain possible.",
            "A small component count or giant component means the available holdout does not support the configured cluster inference; components must not be split post hoc.",
            "The evaluator does not authenticate data providers, rights, source truth, labels, or preregistration timing.",
            "A passing synthetic/software result is not evidence of real-world predictive superiority or deployment authorization."
        ],
    }
    report_fingerprint = hashlib.sha256(_canonical(payload).encode()).hexdigest()
    return {**payload, "report_id": "clusterholdout_" + report_fingerprint[:24], "report_fingerprint": report_fingerprint}
