"""Cluster-bootstrap uncertainty for chronological Over 2.5 calibration drift.

Each window is resampled independently by whole, caller-defined clusters.
Inference assumes independent clusters within each window and independent
sampling errors between windows. Chronological separation and disjoint fixture
IDs do not prove those assumptions. Cluster definitions, holdout custody, and
source authenticity are not verified by this module.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
import hashlib
import json
import math
import random

from .dataset_provenance import verify_dataset_manifest

_LABEL_SCHEMA = "over_2_5_total_match_goals_binary_v1"
_METRICS = ("brier_score", "expected_calibration_error", "maximum_calibration_error")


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


def _time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("manifest window timestamps must be timezone-aware ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("manifest window timestamps must be timezone-aware ISO-8601")
    return parsed


def _metrics(rows: list[dict], bin_count: int) -> dict:
    count = len(rows)
    brier = sum((row["probability"] - row["target"]) ** 2 for row in rows) / count
    bins: list[list[dict]] = [[] for _ in range(bin_count)]
    for row in rows:
        bins[min(int(row["probability"] * bin_count), bin_count - 1)].append(row)
    ece = 0.0
    mce = 0.0
    for bucket in bins:
        if not bucket:
            continue
        mean_probability = sum(row["probability"] for row in bucket) / len(bucket)
        observed_rate = sum(row["target"] for row in bucket) / len(bucket)
        gap = abs(mean_probability - observed_rate)
        ece += len(bucket) / count * gap
        mce = max(mce, gap)
    return {
        "brier_score": brier,
        "expected_calibration_error": ece,
        "maximum_calibration_error": mce,
    }


def _prepare_window(manifest: Mapping, predictions: Sequence[Mapping],
                    *, minimum_clusters: int, bin_count: int) -> tuple[dict, dict]:
    if not isinstance(manifest, Mapping):
        raise ValueError("holdout dataset manifest is invalid")
    try:
        verify_dataset_manifest(manifest)
    except (TypeError, ValueError, KeyError) as exc:
        raise ValueError("holdout dataset manifest is invalid") from exc
    metadata = manifest["metadata"]
    if metadata.get("dataset_role") != "holdout":
        raise ValueError("calibration drift uncertainty requires holdout manifests")
    if metadata.get("label_schema") != _LABEL_SCHEMA:
        raise ValueError("holdout manifest label_schema is not the Over 2.5 binary schema")
    if not isinstance(predictions, Sequence) or isinstance(predictions, (str, bytes)):
        raise ValueError("predictions must be a sequence")

    targets = {row["fixture_id"]: row["target"] for row in manifest["rows"]}
    normalized = []
    seen = set()
    grouped: dict[str, list[dict]] = defaultdict(list)
    for index, raw in enumerate(predictions):
        if not isinstance(raw, Mapping) or set(raw) != {"fixture_id", "probability", "cluster_id"}:
            raise ValueError(f"prediction {index} does not match the exact clustered prediction schema")
        fixture_id = raw["fixture_id"]
        cluster_id = raw["cluster_id"]
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError(f"predictions[{index}].fixture_id must be non-empty")
        if not isinstance(cluster_id, str) or not cluster_id.strip():
            raise ValueError(f"predictions[{index}].cluster_id must be non-empty")
        fixture_id, cluster_id = fixture_id.strip(), cluster_id.strip()
        if fixture_id in seen:
            raise ValueError(f"duplicate prediction fixture_id: {fixture_id}")
        seen.add(fixture_id)
        if fixture_id not in targets:
            raise ValueError(f"prediction fixture {fixture_id} is not in the holdout manifest")
        probability = raw["probability"]
        if isinstance(probability, bool) or not isinstance(probability, (int, float)):
            raise ValueError(f"predictions[{index}].probability must be a finite probability")
        probability = float(probability)
        if not math.isfinite(probability) or not 0.0 <= probability <= 1.0:
            raise ValueError(f"predictions[{index}].probability must be a finite probability")
        row = {"fixture_id": fixture_id, "cluster_id": cluster_id,
               "target": targets[fixture_id], "probability": probability}
        normalized.append(row)
        grouped[cluster_id].append(row)

    if seen != set(targets):
        raise ValueError(
            "predictions do not cover the complete holdout manifest; "
            f"missing={len(set(targets) - seen)}"
        )
    if len(grouped) < minimum_clusters:
        raise ValueError("cluster count is below minimum_clusters")
    normalized.sort(key=lambda row: (row["cluster_id"], row["fixture_id"]))
    for cluster_rows in grouped.values():
        cluster_rows.sort(key=lambda row: row["fixture_id"])
    cluster_ids = sorted(grouped)
    return {
        "dataset_id": metadata["dataset_id"],
        "manifest_fingerprint": manifest["manifest_fingerprint"],
        "sample_size": len(normalized),
        "cluster_count": len(cluster_ids),
        "point_estimates": _metrics(normalized, bin_count),
    }, {key: grouped[key] for key in cluster_ids}


def evaluate_manifest_bound_over25_calibration_drift_uncertainty(
    earlier_manifest: Mapping,
    earlier_predictions: Sequence[Mapping],
    later_manifest: Mapping,
    later_predictions: Sequence[Mapping],
    *,
    minimum_clusters: int = 20,
    bootstrap_replicates: int = 5000,
    bin_count: int = 10,
) -> dict:
    """Estimate percentile CIs for later-minus-earlier calibration metric changes."""
    if isinstance(minimum_clusters, bool) or not isinstance(minimum_clusters, int) or minimum_clusters < 2:
        raise ValueError("minimum_clusters must be an integer of at least two")
    if (isinstance(bootstrap_replicates, bool) or not isinstance(bootstrap_replicates, int)
            or bootstrap_replicates < 1000):
        raise ValueError("bootstrap_replicates must be an integer of at least 1000")
    if isinstance(bin_count, bool) or not isinstance(bin_count, int) or not 2 <= bin_count <= 20:
        raise ValueError("bin_count must be an integer from 2 through 20")

    earlier, earlier_groups = _prepare_window(
        earlier_manifest, earlier_predictions,
        minimum_clusters=minimum_clusters, bin_count=bin_count,
    )
    later, later_groups = _prepare_window(
        later_manifest, later_predictions,
        minimum_clusters=minimum_clusters, bin_count=bin_count,
    )
    earlier_start = _time(earlier_manifest["metadata"]["window_start_utc"])
    earlier_end = _time(earlier_manifest["metadata"]["window_end_utc"])
    later_start = _time(later_manifest["metadata"]["window_start_utc"])
    later_end = _time(later_manifest["metadata"]["window_end_utc"])
    if earlier_start >= earlier_end or later_start >= later_end:
        raise ValueError("holdout windows must have positive duration")
    if earlier_end > later_start:
        raise ValueError("holdout windows must be chronological and non-overlapping")
    earlier_ids = {row["fixture_id"] for row in earlier_manifest["rows"]}
    later_ids = {row["fixture_id"] for row in later_manifest["rows"]}
    if earlier_ids & later_ids:
        raise ValueError("holdout manifests must not share fixture IDs")

    input_payload = {
        "schema": "omegaplus-manifest-bound-calibration-drift-uncertainty-input-v1",
        "earlier_manifest": earlier["manifest_fingerprint"],
        "later_manifest": later["manifest_fingerprint"],
        "earlier_predictions": [
            {"fixture_id": row["fixture_id"], "cluster_id": row["cluster_id"],
             "target": row["target"], "probability": row["probability"]}
            for cluster_id in sorted(earlier_groups) for row in earlier_groups[cluster_id]
        ],
        "later_predictions": [
            {"fixture_id": row["fixture_id"], "cluster_id": row["cluster_id"],
             "target": row["target"], "probability": row["probability"]}
            for cluster_id in sorted(later_groups) for row in later_groups[cluster_id]
        ],
        "minimum_clusters": minimum_clusters,
        "bootstrap_replicates": bootstrap_replicates,
        "bin_count": bin_count,
    }
    input_fingerprint = hashlib.sha256(_canonical(input_payload).encode("utf-8")).hexdigest()
    rng = random.Random(int(input_fingerprint[:16], 16))
    samples = {metric: [] for metric in _METRICS}
    for _ in range(bootstrap_replicates):
        resampled = []
        for groups in (earlier_groups, later_groups):
            cluster_ids = sorted(groups)
            draw = []
            for _ in range(len(cluster_ids)):
                draw.extend(groups[cluster_ids[rng.randrange(len(cluster_ids))]])
            resampled.append(_metrics(draw, bin_count))
        for metric in _METRICS:
            samples[metric].append(resampled[1][metric] - resampled[0][metric])

    deltas = {
        metric: later["point_estimates"][metric] - earlier["point_estimates"][metric]
        for metric in _METRICS
    }
    intervals = {
        metric: {"lower": _quantile(values, 0.025), "upper": _quantile(values, 0.975)}
        for metric, values in samples.items()
    }
    payload = {
        "report_schema": "omegaplus-manifest-bound-calibration-drift-uncertainty-v1",
        "market": "over_2_5_total_match_goals",
        "earlier_window": earlier,
        "later_window": later,
        "later_minus_earlier": deltas,
        "bootstrap_95pct_intervals_for_deltas": intervals,
        "bootstrap_method": "independent_whole_cluster_percentile_bootstrap_by_window",
        "bootstrap_replicates": bootstrap_replicates,
        "minimum_clusters_per_window": minimum_clusters,
        "bin_count": bin_count,
        "cluster_independence_assumed_within_each_window": True,
        "cluster_definition_verified": False,
        "between_window_independence_assumed": True,
        "windows_independent_by_design": False,
        "drift_significance_tested": False,
        "intervals_are_not_a_formal_hypothesis_test": True,
        "holdout_custody_verified": False,
        "source_authenticity_verified": False,
        "temporal_generalization_proven": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "research_only": True,
        "input_fingerprint": input_fingerprint,
    }
    payload["report_fingerprint"] = hashlib.sha256(
        _canonical(payload).encode("utf-8")
    ).hexdigest()
    return payload
