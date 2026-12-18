"""Sensitivity analysis across caller-selected temporal bootstrap block lengths.

This module reports how the paired holdout-loss delta distribution changes
under different contiguous block lengths. It is a diagnostic only: it does
not select a preferred block length or establish statistical significance.
"""
from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence

from .temporal_cluster_bootstrap import resample_paired_temporal_cluster_deltas


def _nearest_rank(values: Sequence[float], probability: float) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(probability * len(ordered)) - 1)
    return ordered[index]


def analyze_temporal_block_length_sensitivity(
    earlier: Mapping[str, Sequence[float]],
    later: Mapping[str, Sequence[float]],
    ordered_cluster_ids: Sequence[str],
    *,
    block_lengths: Sequence[int],
    replicates: int,
    seed: int,
) -> list[dict[str, float | int]]:
    """Summarize paired bootstrap deltas for each explicitly supplied block length.

    The same base seed and stable sorted block-length order make results
    reproducible. Separate deterministic RNG streams are used per length.
    Percentile bounds use the nearest-rank empirical quantile convention.
    """
    if not isinstance(block_lengths, Sequence) or isinstance(block_lengths, (str, bytes)):
        raise ValueError("block_lengths must be a sequence")
    if len(block_lengths) < 2:
        raise ValueError("at least two block lengths are required for sensitivity analysis")
    if any(isinstance(value, bool) or not isinstance(value, int) for value in block_lengths):
        raise ValueError("block lengths must be integers")
    lengths = sorted(block_lengths)
    if len(lengths) != len(set(lengths)):
        raise ValueError("block lengths must be unique")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")
    if isinstance(replicates, bool) or not isinstance(replicates, int) or replicates < 1:
        raise ValueError("replicates must be a positive integer")

    cluster_count = len(ordered_cluster_ids)
    if any(length < 2 or length > cluster_count for length in lengths):
        raise ValueError("each block length must be from 2 through cluster count")

    summaries: list[dict[str, float | int]] = []
    for index, block_length in enumerate(lengths):
        samples, _ = resample_paired_temporal_cluster_deltas(
            earlier,
            later,
            ordered_cluster_ids,
            block_length=block_length,
            replicates=replicates,
            rng=random.Random(seed + index),
        )
        ordered = sorted(samples)
        summaries.append({
            "block_length": block_length,
            "replicates": replicates,
            "mean_delta": math.fsum(samples) / len(samples),
            "median_delta": _nearest_rank(ordered, 0.50),
            "lower_95": _nearest_rank(ordered, 0.025),
            "upper_95": _nearest_rank(ordered, 0.975),
            "probability_delta_positive": sum(value > 0 for value in samples) / len(samples),
        })
    return summaries
