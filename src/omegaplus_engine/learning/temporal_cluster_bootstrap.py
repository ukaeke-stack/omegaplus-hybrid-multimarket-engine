"""Temporal moving-block bootstrap primitives for paired Over 2.5 clusters.

Chronology is derived from manifest kickoff timestamps, not cluster labels.
Non-overlapping cluster time intervals are required; overlapping or tied
intervals cannot be safely linearized by this adapter.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
import math
import random


def _parse_time(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("kickoff_at_utc must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("kickoff_at_utc must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("kickoff_at_utc must be timezone-aware")
    return parsed


def ordered_temporal_cluster_ids(
    manifest: Mapping,
    assignments: Mapping[str, str],
) -> list[str]:
    """Return clusters ordered by kickoff interval; reject ambiguous chronology."""
    rows = manifest.get("rows") if isinstance(manifest, Mapping) else None
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
        raise ValueError("manifest rows must be a non-empty sequence")
    intervals: dict[str, list[datetime]] = {}
    fixture_ids = set()
    for row in rows:
        if not isinstance(row, Mapping):
            raise ValueError("manifest rows must be mappings")
        fixture_id = row.get("fixture_id")
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError("manifest fixture IDs must be non-empty strings")
        fixture_id = fixture_id.strip()
        if fixture_id in fixture_ids:
            raise ValueError("manifest fixture IDs must be unique")
        fixture_ids.add(fixture_id)
        cluster_id = assignments.get(fixture_id)
        if not isinstance(cluster_id, str) or not cluster_id.strip():
            raise ValueError("every fixture must have a non-empty cluster assignment; assignments must exactly cover manifest fixtures")
        kickoff = _parse_time(row.get("kickoff_at_utc"))
        intervals.setdefault(cluster_id.strip(), []).append(kickoff)

    if set(assignments) != fixture_ids:
        raise ValueError("cluster assignments must exactly cover manifest fixtures")

    spans = sorted(
        ((min(times), max(times), cluster_id) for cluster_id, times in intervals.items()),
        key=lambda item: (item[0], item[1], item[2]),
    )
    for previous, current in zip(spans, spans[1:]):
        if previous[1] >= current[0]:
            raise ValueError("cluster kickoff intervals overlap or have ambiguous ordering")
    return [cluster_id for _, _, cluster_id in spans]


def resample_paired_temporal_cluster_deltas(
    earlier: Mapping[str, Sequence[float]],
    later: Mapping[str, Sequence[float]],
    ordered_cluster_ids: Sequence[str],
    *,
    block_length: int,
    replicates: int,
    rng: random.Random,
) -> tuple[list[float], int]:
    """Circular moving-block bootstrap of paired cluster identities.

    Each draw samples contiguous blocks from the ordered cluster sequence,
    wrapping at the end, then truncates to the original cluster count.
    """
    if not isinstance(ordered_cluster_ids, Sequence) or isinstance(
        ordered_cluster_ids, (str, bytes)
    ):
        raise ValueError("ordered_cluster_ids must be a sequence")
    ids = list(ordered_cluster_ids)
    if len(ids) < 2 or len(ids) != len(set(ids)):
        raise ValueError("ordered_cluster_ids must contain at least two unique IDs")
    if (tuple(earlier) != tuple(ids) or tuple(later) != tuple(ids)):
        raise ValueError("both holdout windows must contain the exact ordered cluster IDs in insertion order")
    if (isinstance(block_length, bool) or not isinstance(block_length, int)
            or block_length < 2 or block_length > len(ids)):
        raise ValueError("block_length must be an integer from 2 through cluster count")
    if isinstance(replicates, bool) or not isinstance(replicates, int) or replicates < 1:
        raise ValueError("replicates must be a positive integer")
    if not isinstance(rng, random.Random):
        raise ValueError("rng must be an instance of random.Random")

    for cluster_id in ids:
        if not earlier[cluster_id] or not later[cluster_id]:
            raise ValueError("each paired cluster must contain losses in both windows")
        for value in (*earlier[cluster_id], *later[cluster_id]):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError("cluster losses must be finite numeric values")

    cluster_count = len(ids)
    blocks_per_replicate = math.ceil(cluster_count / block_length)
    samples = []
    for _ in range(replicates):
        sampled = []
        for _ in range(blocks_per_replicate):
            start = rng.randrange(cluster_count)
            sampled.extend(ids[(start + offset) % cluster_count]
                           for offset in range(block_length))
        sampled = sampled[:cluster_count]
        earlier_total = earlier_n = later_total = later_n = 0.0
        for cluster_id in sampled:
            early = earlier[cluster_id]
            late = later[cluster_id]
            earlier_total += sum(early)
            earlier_n += len(early)
            later_total += sum(late)
            later_n += len(late)
        samples.append(later_total / later_n - earlier_total / earlier_n)
    return samples, blocks_per_replicate


def verify_matching_temporal_cluster_order(
    earlier_manifest: Mapping,
    earlier_assignments: Mapping[str, str],
    later_manifest: Mapping,
    later_assignments: Mapping[str, str],
) -> list[str]:
    """Require both windows to declare the same stable IDs in the same chronology."""
    earlier_order = ordered_temporal_cluster_ids(earlier_manifest, earlier_assignments)
    later_order = ordered_temporal_cluster_ids(later_manifest, later_assignments)
    if earlier_order != later_order:
        raise ValueError("holdout windows have different chronological cluster identity order")
    return earlier_order
