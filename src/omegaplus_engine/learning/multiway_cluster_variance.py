"""Multiway cluster-robust variance for a fixture-weighted mean.

Implements the inclusion-exclusion cluster sandwich for an intercept-only
estimand. Each clustering dimension assigns exactly one label to each row.
This is a variance component, not a complete inferential procedure.
"""
from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence
from statistics import NormalDist
from typing import Hashable


def multiway_clustered_mean_variance(
    values: Sequence[float],
    cluster_dimensions: Mapping[str, Sequence[Hashable]],
) -> dict:
    """Estimate variance of the unweighted mean with multiway clustering.

    For every non-empty subset of clustering dimensions, aggregate centered
    observations by the joint labels and add squared cluster scores using
    inclusion-exclusion signs. No finite-sample correction is applied.

    A negative estimate is possible in finite samples. It is reported as-is;
    standard_error is None rather than silently clipping it to zero.
    """
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence) or len(values) < 2:
        raise ValueError("values must be a sequence with at least two observations")
    numeric = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError("values must contain only finite numeric observations")
        numeric.append(float(value))
    if not isinstance(cluster_dimensions, Mapping) or not cluster_dimensions:
        raise ValueError("cluster_dimensions must be a non-empty mapping")

    dimensions = []
    for name, labels in cluster_dimensions.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("cluster dimension names must be non-empty strings")
        if isinstance(labels, (str, bytes)) or not isinstance(labels, Sequence) or len(labels) != len(numeric):
            raise ValueError(f"cluster labels for {name} must match the observation count")
        normalized = []
        for label in labels:
            if label is None:
                raise ValueError(f"cluster labels for {name} cannot be null")
            try:
                hash(label)
            except TypeError as exc:
                raise ValueError(f"cluster labels for {name} must be hashable") from exc
            normalized.append(label)
        unique_count = len(set(normalized))
        if unique_count < 2:
            raise ValueError(f"cluster dimension {name} must contain at least two clusters")
        dimensions.append((name, normalized, unique_count))

    names = [item[0] for item in dimensions]
    if len(set(names)) != len(names):
        raise ValueError("cluster dimension names must be unique")

    mean = math.fsum(numeric) / len(numeric)
    centered = [value - mean for value in numeric]
    variance_numerator = 0.0
    components = []

    for subset_size in range(1, len(dimensions) + 1):
        sign = 1.0 if subset_size % 2 else -1.0
        for subset in itertools.combinations(dimensions, subset_size):
            buckets = {}
            for index, residual in enumerate(centered):
                key = tuple(item[1][index] for item in subset)
                buckets[key] = buckets.get(key, 0.0) + residual
            component = math.fsum(score * score for score in buckets.values())
            variance_numerator += sign * component
            components.append({
                "dimensions": [item[0] for item in subset],
                "intersection_cluster_count": len(buckets),
                "sign": int(sign),
                "sum_squared_cluster_scores": component,
            })

    variance = variance_numerator / (len(numeric) ** 2)
    return {
        "schema": "omegaplus-multiway-cluster-mean-variance-v1",
        "method": "inclusion_exclusion_multiway_cluster_sandwich",
        "observation_count": len(numeric),
        "dimension_cluster_counts": {name: count for name, _, count in dimensions},
        "dimension_count": len(dimensions),
        "mean": mean,
        "variance_estimate": variance,
        "standard_error": math.sqrt(variance) if variance >= 0 else None,
        "variance_estimate_nonnegative": variance >= 0,
        "finite_sample_correction": False,
        "components": components,
        "limitations": [
            "Each dimension assigns one cluster label per observation; multi-membership clustering is not represented.",
            "The estimator is asymptotic and has no finite-sample correction.",
            "The inclusion-exclusion estimate can be negative in finite samples.",
            "No degrees-of-freedom rule, confidence interval, p-value, bootstrap, or model comparison is provided by this variance-only function.",
            "Cluster labels and their provenance are caller-supplied and unauthenticated.",
            "The estimator does not prove that the supplied dimensions capture all dependence.",
        ],
        "research_only": True,
        "model_performance_evidence": False,
    }



def multiway_clustered_mean_inference(
    values: Sequence[float],
    cluster_dimensions: Mapping[str, Sequence[Hashable]],
    *,
    confidence_level: float = 0.95,
    minimum_clusters_per_dimension: int = 30,
) -> dict:
    """Return a conservative-gated, asymptotic normal interval for the mean.

    The minimum cluster threshold is an explicit operational safeguard, not
    a theorem guaranteeing valid inference. This routine deliberately refuses
    inference when any dimension has too few clusters or when the sandwich
    variance is non-positive. It does not offer a small-sample correction.
    """
    if isinstance(confidence_level, bool) or not isinstance(confidence_level, (int, float)):
        raise ValueError("confidence_level must be numeric")
    if not 0 < float(confidence_level) < 1:
        raise ValueError("confidence_level must be between zero and one")
    if (
        isinstance(minimum_clusters_per_dimension, bool)
        or not isinstance(minimum_clusters_per_dimension, int)
        or minimum_clusters_per_dimension < 2
    ):
        raise ValueError("minimum_clusters_per_dimension must be an integer of at least two")

    variance_report = multiway_clustered_mean_variance(values, cluster_dimensions)
    cluster_counts = variance_report["dimension_cluster_counts"]
    underpowered = {
        name: count for name, count in cluster_counts.items()
        if count < minimum_clusters_per_dimension
    }
    base = {
        "schema": "omegaplus-multiway-cluster-mean-inference-v1",
        "method": "asymptotic_normal_wald_interval_with_cluster_count_gate",
        "variance_report": variance_report,
        "confidence_level": float(confidence_level),
        "minimum_clusters_per_dimension": minimum_clusters_per_dimension,
        "small_sample_gate_passed": not underpowered,
        "dimensions_below_cluster_threshold": underpowered,
        "inference_available": False,
        "confidence_interval": None,
        "test_statistic": None,
        "two_sided_p_value": None,
        "limitations": [
            "The cluster-count threshold is a conservative operational heuristic, not a proof of valid coverage.",
            "Normal critical values are asymptotic; no Satterthwaite or other finite-sample degrees-of-freedom correction is applied.",
            "Multiway cluster-robust inference can remain unreliable with few clusters or highly unbalanced cluster sizes.",
            "The interval concerns a single mean only and is not a paired model-comparison test.",
            "Caller-supplied cluster dimensions may omit important dependence or encode it incorrectly.",
        ],
        "research_only": True,
        "model_performance_evidence": False,
    }
    if underpowered:
        base["inference_status"] = "insufficient_clusters"
        return base

    variance = variance_report["variance_estimate"]
    if variance <= 0:
        base["inference_status"] = "nonpositive_variance_estimate"
        return base

    standard_error = math.sqrt(variance)
    alpha = 1.0 - float(confidence_level)
    normal = NormalDist()
    critical = normal.inv_cdf(1.0 - alpha / 2.0)
    mean = variance_report["mean"]
    statistic = mean / standard_error
    p_value = math.erfc(abs(statistic) / math.sqrt(2.0))
    base.update({
        "inference_available": True,
        "inference_status": "asymptotic_interval_available",
        "critical_value": critical,
        "confidence_interval": [
            mean - critical * standard_error,
            mean + critical * standard_error,
        ],
        "test_statistic": statistic,
        "two_sided_p_value": p_value,
    })
    return base
