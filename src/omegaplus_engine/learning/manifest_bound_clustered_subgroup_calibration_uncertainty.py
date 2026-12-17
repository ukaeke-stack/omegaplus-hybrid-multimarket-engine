"""Cluster-bootstrap uncertainty for manifest-bound Over 2.5 subgroup calibration.

Clusters are caller-defined and resampled as whole units within each
competition-season group. Percentile intervals are descriptive uncertainty
summaries, not formal tests, multiplicity-adjusted comparisons, or proof of
independence, holdout custody, source authenticity, or transportability.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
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


def _probability(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite probability")
    number = float(value)
    if not math.isfinite(number) or not 0.0 <= number <= 1.0:
        raise ValueError(f"{field} must be a finite probability")
    return number


def _metrics(rows: list[dict], bin_count: int) -> dict:
    count = len(rows)
    brier = sum((row["probability"] - row["target"]) ** 2 for row in rows) / count
    bins: list[list[dict]] = [[] for _ in range(bin_count)]
    for row in rows:
        index = min(int(row["probability"] * bin_count), bin_count - 1)
        bins[index].append(row)
    ece = 0.0
    mce = 0.0
    for bucket in bins:
        if not bucket:
            continue
        predicted = sum(row["probability"] for row in bucket) / len(bucket)
        observed = sum(row["target"] for row in bucket) / len(bucket)
        gap = abs(predicted - observed)
        ece += len(bucket) / count * gap
        mce = max(mce, gap)
    return {
        "brier_score": brier,
        "expected_calibration_error": ece,
        "maximum_calibration_error": mce,
    }


def _percentile(sorted_values: list[float], probability: float) -> float:
    position = (len(sorted_values) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    fraction = position - lower
    return sorted_values[lower] * (1.0 - fraction) + sorted_values[upper] * fraction


def evaluate_manifest_bound_over25_clustered_subgroup_calibration_uncertainty(
    manifest: Mapping,
    predictions: Sequence[Mapping],
    competition_season_assignments: Mapping[str, str],
    cluster_assignments: Mapping[str, str],
    *,
    minimum_group_size: int = 100,
    minimum_cluster_count: int = 20,
    bin_count: int = 10,
    bootstrap_replicates: int = 2000,
    minimum_valid_replicates: int | None = None,
) -> dict:
    """Estimate within-group calibration metric intervals by whole-cluster bootstrap."""
    if isinstance(minimum_group_size, bool) or not isinstance(minimum_group_size, int) or minimum_group_size < 2:
        raise ValueError("minimum_group_size must be an integer of at least two")
    if isinstance(minimum_cluster_count, bool) or not isinstance(minimum_cluster_count, int) or minimum_cluster_count < 2:
        raise ValueError("minimum_cluster_count must be an integer of at least two")
    if isinstance(bin_count, bool) or not isinstance(bin_count, int) or not 2 <= bin_count <= 20:
        raise ValueError("bin_count must be an integer from 2 through 20")
    if isinstance(bootstrap_replicates, bool) or not isinstance(bootstrap_replicates, int) or bootstrap_replicates < 100:
        raise ValueError("bootstrap_replicates must be an integer of at least 100")
    if minimum_valid_replicates is None:
        minimum_valid_replicates = math.ceil(bootstrap_replicates * 0.8)
    if (isinstance(minimum_valid_replicates, bool)
            or not isinstance(minimum_valid_replicates, int)
            or not 1 <= minimum_valid_replicates <= bootstrap_replicates):
        raise ValueError("minimum_valid_replicates must be between 1 and bootstrap_replicates")
    if not isinstance(manifest, Mapping):
        raise ValueError("holdout dataset manifest is invalid")
    try:
        verify_dataset_manifest(manifest)
    except (TypeError, ValueError, KeyError) as exc:
        raise ValueError("holdout dataset manifest is invalid") from exc
    metadata = manifest["metadata"]
    if metadata.get("dataset_role") != "holdout":
        raise ValueError("clustered subgroup uncertainty requires a holdout manifest")
    if metadata.get("label_schema") != _LABEL_SCHEMA:
        raise ValueError("holdout manifest label_schema is not the Over 2.5 binary schema")
    targets = {row["fixture_id"]: row["target"] for row in manifest["rows"]}
    fixture_ids = set(targets)
    if not isinstance(competition_season_assignments, Mapping) or set(competition_season_assignments) != fixture_ids:
        raise ValueError("competition-season assignments must cover exactly the manifest fixture IDs")
    if not isinstance(cluster_assignments, Mapping) or set(cluster_assignments) != fixture_ids:
        raise ValueError("cluster assignments must cover exactly the manifest fixture IDs")
    if not isinstance(predictions, Sequence) or isinstance(predictions, (str, bytes)):
        raise ValueError("predictions must be a sequence")

    seen = set()
    grouped: dict[str, list[dict]] = defaultdict(list)
    for index, raw in enumerate(predictions):
        if not isinstance(raw, Mapping) or set(raw) != {"fixture_id", "probability"}:
            raise ValueError(f"prediction {index} does not match the exact calibration schema")
        fixture_id = raw["fixture_id"]
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError(f"predictions[{index}].fixture_id must be non-empty")
        fixture_id = fixture_id.strip()
        if fixture_id in seen:
            raise ValueError(f"duplicate prediction fixture_id: {fixture_id}")
        seen.add(fixture_id)
        if fixture_id not in fixture_ids:
            raise ValueError(f"prediction fixture {fixture_id} is not in the holdout manifest")
        group_id = competition_season_assignments[fixture_id]
        cluster_id = cluster_assignments[fixture_id]
        if not isinstance(group_id, str) or not group_id.strip():
            raise ValueError(f"competition-season assignment for {fixture_id} must be non-empty")
        if not isinstance(cluster_id, str) or not cluster_id.strip():
            raise ValueError(f"cluster assignment for {fixture_id} must be non-empty")
        grouped[group_id.strip()].append({
            "fixture_id": fixture_id,
            "cluster_id": cluster_id.strip(),
            "target": targets[fixture_id],
            "probability": _probability(raw["probability"], f"predictions[{index}].probability"),
        })
    if seen != fixture_ids:
        raise ValueError(f"predictions do not cover the complete holdout manifest; missing={len(fixture_ids - seen)}")

    normalized_assignments = {
        fixture_id: {
            "competition_season_id": competition_season_assignments[fixture_id].strip(),
            "cluster_id": cluster_assignments[fixture_id].strip(),
        }
        for fixture_id in sorted(fixture_ids)
    }
    normalized_predictions = [
        {"fixture_id": fixture_id, "probability": next(
            row["probability"] for members in grouped.values() for row in members
            if row["fixture_id"] == fixture_id
        )}
        for fixture_id in sorted(fixture_ids)
    ]
    input_payload = {
        "manifest_fingerprint": manifest["manifest_fingerprint"],
        "predictions": normalized_predictions,
        "assignments": normalized_assignments,
        "minimum_group_size": minimum_group_size,
        "minimum_cluster_count": minimum_cluster_count,
        "bin_count": bin_count,
        "bootstrap_replicates": bootstrap_replicates,
        "minimum_valid_replicates": minimum_valid_replicates,
    }
    input_fingerprint = hashlib.sha256(_canonical(input_payload).encode("utf-8")).hexdigest()

    reports = []
    for group_id in sorted(grouped):
        rows = sorted(grouped[group_id], key=lambda row: row["fixture_id"])
        clusters: dict[str, list[dict]] = defaultdict(list)
        for row in rows:
            clusters[row["cluster_id"]].append(row)
        cluster_ids = sorted(clusters)
        positives = sum(row["target"] for row in rows)
        base = {
            "competition_season_id": group_id,
            "sample_size": len(rows),
            "positive_count": positives,
            "negative_count": len(rows) - positives,
            "cluster_count": len(cluster_ids),
        }
        reason = None
        if len(rows) < minimum_group_size:
            reason = "below_minimum_group_size"
        elif positives == 0 or positives == len(rows):
            reason = "single_target_class"
        elif len(cluster_ids) < minimum_cluster_count:
            reason = "below_minimum_cluster_count"
        if reason:
            reports.append({**base, "status": "not_evaluable", "reason": reason,
                            "point_estimates": None, "uncertainty": None})
            continue

        point = _metrics(rows, bin_count)
        seed_material = hashlib.sha256(
            f"{input_fingerprint}:{group_id}".encode("utf-8")
        ).hexdigest()
        rng = random.Random(int(seed_material[:16], 16))
        samples = {metric: [] for metric in _METRICS}
        invalid_class_replicates = 0
        for _ in range(bootstrap_replicates):
            selected = [rng.choice(cluster_ids) for _ in cluster_ids]
            resampled = [
                row
                for cluster_id in selected
                for row in clusters[cluster_id]
            ]
            sample_positive = sum(row["target"] for row in resampled)
            if sample_positive == 0 or sample_positive == len(resampled):
                invalid_class_replicates += 1
                continue
            measured = _metrics(resampled, bin_count)
            for metric in _METRICS:
                samples[metric].append(measured[metric])

        valid_count = len(samples["brier_score"])
        if valid_count < minimum_valid_replicates:
            reports.append({
                **base, "status": "uncertainty_not_estimable",
                "reason": "insufficient_valid_bootstrap_replicates",
                "point_estimates": point,
                "uncertainty": None,
                "valid_bootstrap_replicates": valid_count,
                "invalid_single_class_replicates": invalid_class_replicates,
            })
            continue
        intervals = {}
        for metric in _METRICS:
            ordered = sorted(samples[metric])
            intervals[metric] = {
                "lower_95pct": _percentile(ordered, 0.025),
                "upper_95pct": _percentile(ordered, 0.975),
            }
        reports.append({
            **base,
            "status": "evaluated",
            "reason": None,
            "point_estimates": point,
            "uncertainty": {
                "method": "within_group_whole_cluster_percentile_bootstrap",
                "confidence_level": 0.95,
                "intervals": intervals,
                "bootstrap_replicates_requested": bootstrap_replicates,
                "bootstrap_replicates_valid": valid_count,
                "invalid_single_class_replicates": invalid_class_replicates,
            },
        })

    report = {
        "report_schema": "omegaplus-manifest-bound-over25-clustered-subgroup-calibration-uncertainty-v1",
        "market": "over_2_5_total_match_goals",
        "dataset_id": metadata["dataset_id"],
        "manifest_fingerprint": manifest["manifest_fingerprint"],
        "input_fingerprint": input_fingerprint,
        "sample_size": len(targets),
        "competition_season_count": len(grouped),
        "minimum_group_size": minimum_group_size,
        "minimum_cluster_count": minimum_cluster_count,
        "bin_count": bin_count,
        "bootstrap_replicates": bootstrap_replicates,
        "minimum_valid_replicates": minimum_valid_replicates,
        "groups": reports,
        "cluster_assignments_coverage_verified": True,
        "cluster_independence_assumed_within_each_group": True,
        "cluster_definition_verified": False,
        "between_group_independence_assumed": False,
        "multiple_comparison_adjustment_applied": False,
        "intervals_are_not_formal_hypothesis_tests": True,
        "holdout_custody_verified": False,
        "source_authenticity_verified": False,
        "transportability_proven": False,
        "champion_selection_authorized_by_this_report": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "research_only": True,
    }
    report["report_fingerprint"] = hashlib.sha256(
        _canonical(report).encode("utf-8")
    ).hexdigest()
    return report
