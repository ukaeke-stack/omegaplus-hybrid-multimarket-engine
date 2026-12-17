"""Cluster-aware paired Brier uncertainty for binary Over 2.5 evaluation.

Clusters must be defined independently of outcomes (for example, competition-
season-round). Resampling whole clusters preserves within-cluster dependence.
This is a research diagnostic, not a causal or forecasting authorization.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
import hashlib
import json
import math
import random

_SCHEMA = "omegaplus-cluster-paired-brier-v1"


def _canonical(value: object) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    )


def _probability(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite probability")
    number = float(value)
    if not math.isfinite(number) or not 0.0 <= number <= 1.0:
        raise ValueError(f"{field} must be a finite probability")
    return number


def _quantile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def evaluate_clustered_paired_brier(
    rows: Sequence[Mapping],
    *,
    minimum_clusters: int = 20,
    bootstrap_replicates: int = 10000,
) -> dict:
    """Estimate paired Brier improvement with a cluster bootstrap percentile CI.

    Positive improvement means lower candidate Brier loss. Each bootstrap
    replicate samples the observed clusters with replacement and includes all
    fixtures belonging to each sampled cluster. Cluster IDs must represent
    plausibly independent units chosen without reference to model outcomes.
    """
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
        raise ValueError("rows must be a non-empty sequence")
    if (isinstance(minimum_clusters, bool) or not isinstance(minimum_clusters, int)
            or minimum_clusters < 2):
        raise ValueError("minimum_clusters must be an integer of at least two")
    if (isinstance(bootstrap_replicates, bool)
            or not isinstance(bootstrap_replicates, int)
            or bootstrap_replicates < 1000):
        raise ValueError("bootstrap_replicates must be an integer of at least 1000")

    normalized = []
    seen = set()
    grouped = defaultdict(list)
    for index, raw in enumerate(rows):
        expected = {
            "fixture_id", "cluster_id", "target_over_2_5",
            "baseline_probability", "candidate_probability",
        }
        if not isinstance(raw, Mapping) or set(raw) != expected:
            raise ValueError(f"row {index} does not match the exact clustered schema")
        fixture_id, cluster_id = raw["fixture_id"], raw["cluster_id"]
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError(f"rows[{index}].fixture_id must be non-empty")
        if not isinstance(cluster_id, str) or not cluster_id.strip():
            raise ValueError(f"rows[{index}].cluster_id must be non-empty")
        fixture_id, cluster_id = fixture_id.strip(), cluster_id.strip()
        if fixture_id in seen:
            raise ValueError(f"duplicate fixture_id: {fixture_id}")
        seen.add(fixture_id)
        target = raw["target_over_2_5"]
        if type(target) is not int or target not in (0, 1):
            raise ValueError(f"rows[{index}].target_over_2_5 must be integer 0 or 1")
        row = {
            "fixture_id": fixture_id,
            "cluster_id": cluster_id,
            "target_over_2_5": target,
            "baseline_probability": _probability(
                raw["baseline_probability"], f"rows[{index}].baseline_probability"
            ),
            "candidate_probability": _probability(
                raw["candidate_probability"], f"rows[{index}].candidate_probability"
            ),
        }
        normalized.append(row)
        grouped[cluster_id].append(row)

    if len(grouped) < minimum_clusters:
        raise ValueError("cluster count is below minimum_clusters")
    if len({row["target_over_2_5"] for row in normalized}) != 2:
        raise ValueError("evaluation sample must contain both target classes")

    normalized.sort(key=lambda row: (row["cluster_id"], row["fixture_id"]))
    cluster_ids = sorted(grouped)
    cluster_improvements = {}
    baseline_total = candidate_total = 0.0
    for cluster_id in cluster_ids:
        cluster_rows = grouped[cluster_id]
        cluster_improvements[cluster_id] = [
            (row["baseline_probability"] - row["target_over_2_5"]) ** 2
            - (row["candidate_probability"] - row["target_over_2_5"]) ** 2
            for row in cluster_rows
        ]
        baseline_total += sum(
            (row["baseline_probability"] - row["target_over_2_5"]) ** 2
            for row in cluster_rows
        )
        candidate_total += sum(
            (row["candidate_probability"] - row["target_over_2_5"]) ** 2
            for row in cluster_rows
        )

    n = len(normalized)
    observed = (baseline_total - candidate_total) / n
    payload = {"schema": _SCHEMA, "rows": normalized}
    input_fingerprint = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    rng = random.Random(int(input_fingerprint[:16], 16))
    cluster_count = len(cluster_ids)
    bootstrap_improvements = []
    for _ in range(bootstrap_replicates):
        sampled_ids = [cluster_ids[rng.randrange(cluster_count)]
                       for _ in range(cluster_count)]
        numerator = 0.0
        denominator = 0
        for cluster_id in sampled_ids:
            values = cluster_improvements[cluster_id]
            numerator += sum(values)
            denominator += len(values)
        bootstrap_improvements.append(numerator / denominator)

    report = {
        "report_schema": "omegaplus-cluster-paired-brier-report-v1",
        "input_fingerprint": input_fingerprint,
        "sample_size": n,
        "cluster_count": cluster_count,
        "minimum_cluster_size": min(len(grouped[key]) for key in cluster_ids),
        "maximum_cluster_size": max(len(grouped[key]) for key in cluster_ids),
        "baseline_brier": baseline_total / n,
        "candidate_brier": candidate_total / n,
        "candidate_brier_improvement": observed,
        "cluster_bootstrap_95pct_ci": {
            "lower": _quantile(bootstrap_improvements, 0.025),
            "upper": _quantile(bootstrap_improvements, 0.975),
        },
        "bootstrap_replicates": bootstrap_replicates,
        "resampling_seed": input_fingerprint[:16],
        "resampling_unit": "cluster",
        "cluster_independence_assumed": True,
        "cluster_definition_verified": False,
        "calibration_assessed": False,
        "research_only": True,
        "forecasting_authorized": False,
        "production_authorized": False,
    }
    report["report_fingerprint"] = hashlib.sha256(
        _canonical(report).encode("utf-8")
    ).hexdigest()
    return report
