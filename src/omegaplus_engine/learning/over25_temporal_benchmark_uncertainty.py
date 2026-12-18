"""Temporal block uncertainty for paired Over 2.5 benchmark comparisons.

Uses contiguous temporal cluster resampling rather than treating fixtures as
independent observations. Cluster assignments and non-overlapping chronology
must be supplied by the caller; this module cannot authenticate them.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json
import math

from .temporal_block_sensitivity import analyze_temporal_block_length_sensitivity
from .temporal_cluster_bootstrap import ordered_temporal_cluster_ids

_SCHEMA = "omegaplus-over25-temporal-benchmark-uncertainty-v1"


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def evaluate_over25_temporal_benchmark_uncertainty(
    rows: Sequence[Mapping],
    cluster_assignments: Mapping[str, str],
    *,
    block_lengths: Sequence[int],
    replicates: int = 2000,
    random_seed: int = 20261218,
    minimum_sample_size: int = 100,
) -> dict[str, object]:
    """Estimate candidate-minus-benchmark Brier deltas using temporal blocks.

    Negative deltas favor the candidate. Input rows must be strictly
    chronological and cluster intervals must not overlap.
    """
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
        raise ValueError("rows must be a non-empty chronological sequence")
    if not isinstance(cluster_assignments, Mapping) or not cluster_assignments:
        raise ValueError("cluster_assignments must be a non-empty mapping")
    if (isinstance(minimum_sample_size, bool)
            or not isinstance(minimum_sample_size, int) or minimum_sample_size < 2):
        raise ValueError("minimum_sample_size must be an integer of at least two")
    if isinstance(replicates, bool) or not isinstance(replicates, int) or replicates < 200:
        raise ValueError("replicates must be an integer of at least 200")
    if isinstance(random_seed, bool) or not isinstance(random_seed, int):
        raise ValueError("random_seed must be an integer")

    manifest_rows = []
    earlier: dict[str, list[float]] = {}
    later: dict[str, list[float]] = {}
    seen = set()
    previous = None
    normalized = []
    expected = {
        "fixture_id", "kickoff_at", "target_over_2_5",
        "candidate_probability", "benchmark_probability",
    }
    for index, raw in enumerate(rows):
        if not isinstance(raw, Mapping) or set(raw) != expected:
            raise ValueError(f"row {index} does not match the exact temporal benchmark schema")
        fixture_id = raw["fixture_id"]
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError(f"rows[{index}].fixture_id must be non-empty")
        fixture_id = fixture_id.strip()
        if fixture_id in seen:
            raise ValueError(f"duplicate fixture_id: {fixture_id}")
        seen.add(fixture_id)
        timestamp = raw["kickoff_at"]
        if not isinstance(timestamp, str) or not timestamp.strip():
            raise ValueError(f"rows[{index}].kickoff_at must be an ISO-8601 timestamp")
        from datetime import datetime
        try:
            parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"rows[{index}].kickoff_at is invalid") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError(f"rows[{index}].kickoff_at must include a timezone")
        if previous is not None and parsed <= previous:
            raise ValueError("rows must be strictly chronological by kickoff_at")
        previous = parsed
        target = raw["target_over_2_5"]
        if type(target) is not int or target not in (0, 1):
            raise ValueError(f"rows[{index}].target_over_2_5 must be integer 0 or 1")
        probabilities = []
        for field in ("candidate_probability", "benchmark_probability"):
            value = raw[field]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"rows[{index}].{field} must be a finite probability")
            value = float(value)
            if not math.isfinite(value) or not 0.0 < value < 1.0:
                raise ValueError(f"rows[{index}].{field} must be strictly between zero and one")
            probabilities.append(value)
        cluster_id = cluster_assignments.get(fixture_id)
        if not isinstance(cluster_id, str) or not cluster_id.strip():
            raise ValueError("every fixture must have a non-empty temporal cluster assignment")
        cluster_id = cluster_id.strip()
        cb = (probabilities[0] - target) ** 2
        bb = (probabilities[1] - target) ** 2
        earlier.setdefault(cluster_id, []).append(bb)
        later.setdefault(cluster_id, []).append(cb)
        manifest_rows.append({"fixture_id": fixture_id, "kickoff_at_utc": timestamp})
        normalized.append({
            "fixture_id": fixture_id, "kickoff_at": parsed.isoformat(),
            "target_over_2_5": target,
            "candidate_probability": probabilities[0],
            "benchmark_probability": probabilities[1],
            "cluster_id": cluster_id,
        })

    if set(cluster_assignments) != seen:
        raise ValueError("cluster assignments must exactly cover manifest fixtures")
    n = len(normalized)
    if n < minimum_sample_size:
        raise ValueError("sample is below minimum_sample_size")
    targets = {row["target_over_2_5"] for row in normalized}
    if len(targets) != 2:
        raise ValueError("benchmark sample must contain both target classes")

    ordered_ids = ordered_temporal_cluster_ids(
        {"rows": manifest_rows}, dict(cluster_assignments)
    )
    summaries = analyze_temporal_block_length_sensitivity(
        earlier, later, ordered_ids, block_lengths=block_lengths,
        replicates=replicates, seed=random_seed,
    )
    result = {
        "report_schema": _SCHEMA,
        "market": "over_2_5_total_match_goals",
        "sample_size": n,
        "temporal_cluster_count": len(ordered_ids),
        "ordered_cluster_ids": ordered_ids,
        "block_length_sensitivity": summaries,
        "negative_delta_favors_candidate": True,
        "input_fingerprint": hashlib.sha256(_canonical({
            "schema": _SCHEMA, "rows": normalized,
            "cluster_assignments": dict(cluster_assignments),
        }).encode("utf-8")).hexdigest(),
        "cluster_chronology_verified_from_input": True,
        "source_authenticity_verified": False,
        "holdout_custody_verified": False,
        "benchmark_independence_verified": False,
        "status": "diagnostic_only",
        "forecasting_authorized": False,
        "production_authorized": False,
    }
    result["report_fingerprint"] = hashlib.sha256(
        _canonical(result).encode("utf-8")
    ).hexdigest()
    return result
