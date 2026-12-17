"""Cluster-bootstrap uncertainty for Over 2.5 calibration diagnostics.

Whole pre-defined clusters are resampled to preserve within-cluster dependence.
Cluster independence and outcome-independent cluster construction remain
assumptions that must be justified by the caller.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
import hashlib
import json
import math
import random

_SCHEMA = "omegaplus-over25-cluster-calibration-v1"


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def _quantile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    low, high = math.floor(position), math.ceil(position)
    if low == high:
        return ordered[low]
    weight = position - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def _metrics(rows: list[dict], bin_count: int) -> dict:
    n = len(rows)
    brier = sum((r["probability"] - r["target_over_2_5"]) ** 2
                for r in rows) / n
    buckets = [[] for _ in range(bin_count)]
    for row in rows:
        index = min(int(row["probability"] * bin_count), bin_count - 1)
        buckets[index].append(row)
    ece = 0.0
    mce = 0.0
    bins = []
    for index, bucket in enumerate(buckets):
        if not bucket:
            bins.append({"bin_index": index, "count": 0,
                         "mean_predicted_probability": None,
                         "observed_over25_rate": None})
            continue
        mean_p = sum(r["probability"] for r in bucket) / len(bucket)
        observed = sum(r["target_over_2_5"] for r in bucket) / len(bucket)
        gap = abs(mean_p - observed)
        ece += len(bucket) / n * gap
        mce = max(mce, gap)
        bins.append({"bin_index": index, "count": len(bucket),
                     "mean_predicted_probability": mean_p,
                     "observed_over25_rate": observed})
    return {"brier_score": brier, "expected_calibration_error": ece,
            "maximum_calibration_error": mce, "reliability_bins": bins}


def evaluate_clustered_over25_calibration(
    rows: Sequence[Mapping],
    *,
    minimum_clusters: int = 20,
    bootstrap_replicates: int = 5000,
    bin_count: int = 10,
) -> dict:
    """Return point calibration metrics and cluster-bootstrap percentile CIs."""
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
        raise ValueError("rows must be a non-empty sequence")
    if (isinstance(minimum_clusters, bool) or not isinstance(minimum_clusters, int)
            or minimum_clusters < 2):
        raise ValueError("minimum_clusters must be an integer of at least two")
    if (isinstance(bootstrap_replicates, bool)
            or not isinstance(bootstrap_replicates, int)
            or bootstrap_replicates < 1000):
        raise ValueError("bootstrap_replicates must be an integer of at least 1000")
    if isinstance(bin_count, bool) or not isinstance(bin_count, int) or not 2 <= bin_count <= 20:
        raise ValueError("bin_count must be an integer from 2 through 20")

    normalized = []
    seen = set()
    grouped = defaultdict(list)
    expected = {"fixture_id", "cluster_id", "target_over_2_5", "probability"}
    for index, raw in enumerate(rows):
        if not isinstance(raw, Mapping) or set(raw) != expected:
            raise ValueError(f"row {index} does not match the exact clustered calibration schema")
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
        probability = raw["probability"]
        if isinstance(probability, bool) or not isinstance(probability, (int, float)):
            raise ValueError(f"rows[{index}].probability must be a finite probability")
        probability = float(probability)
        if not math.isfinite(probability) or not 0.0 <= probability <= 1.0:
            raise ValueError(f"rows[{index}].probability must be a finite probability")
        row = {"fixture_id": fixture_id, "cluster_id": cluster_id,
               "target_over_2_5": target, "probability": probability}
        normalized.append(row)
        grouped[cluster_id].append(row)

    if len(grouped) < minimum_clusters:
        raise ValueError("cluster count is below minimum_clusters")
    if len({row["target_over_2_5"] for row in normalized}) != 2:
        raise ValueError("calibration sample must contain both target classes")
    normalized.sort(key=lambda row: (row["cluster_id"], row["fixture_id"]))
    cluster_ids = sorted(grouped)
    point = _metrics(normalized, bin_count)
    fingerprint = hashlib.sha256(_canonical({
        "schema": _SCHEMA, "rows": normalized, "bin_count": bin_count,
        "bootstrap_replicates": bootstrap_replicates,
    }).encode("utf-8")).hexdigest()
    rng = random.Random(int(fingerprint[:16], 16))
    samples = {key: [] for key in (
        "brier_score", "expected_calibration_error", "maximum_calibration_error"
    )}
    cluster_count = len(cluster_ids)
    for _ in range(bootstrap_replicates):
        draw = []
        for _ in range(cluster_count):
            draw.extend(grouped[cluster_ids[rng.randrange(cluster_count)]])
        result = _metrics(draw, bin_count)
        for key in samples:
            samples[key].append(result[key])

    intervals = {
        key: {"lower": _quantile(values, 0.025),
              "upper": _quantile(values, 0.975)}
        for key, values in samples.items()
    }
    report = {
        "report_schema": "omegaplus-over25-cluster-calibration-report-v1",
        "input_fingerprint": fingerprint,
        "market": "over_2_5_total_match_goals",
        "sample_size": len(normalized),
        "cluster_count": cluster_count,
        "bin_count": bin_count,
        "binning_method": "fixed_width",
        "point_estimates": point,
        "cluster_bootstrap_95pct_intervals": intervals,
        "bootstrap_replicates": bootstrap_replicates,
        "resampling_unit": "whole_cluster_with_replacement",
        "cluster_independence_assumed": True,
        "cluster_definition_verified": False,
        "temporal_validity_verified": False,
        "holdout_custody_verified": False,
        "source_authenticity_verified": False,
        "research_only": True,
        "forecasting_authorized": False,
        "production_authorized": False,
    }
    report["report_fingerprint"] = hashlib.sha256(
        _canonical(report).encode("utf-8")
    ).hexdigest()
    return report
