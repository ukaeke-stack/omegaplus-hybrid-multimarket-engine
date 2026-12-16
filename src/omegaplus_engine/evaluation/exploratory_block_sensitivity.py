"""Exploratory sensitivity diagnostics for paired chronological block tests.

This module is deliberately separate from the preregistered primary evaluator.
Its output must not replace a registered test or be used for post-hoc model
selection. It shows how the block sign-flip result changes under caller-chosen
block lengths; it does not establish that any length is statistically valid.
"""
from __future__ import annotations

import math
import random
from collections.abc import Iterable


def exploratory_block_sign_flip_sensitivity(
    differences: Iterable[float],
    *,
    block_lengths: Iterable[int],
    seed: int = 0,
    exact_block_limit: int = 16,
    monte_carlo_draws: int = 20_000,
) -> dict:
    """Return exploratory two-sided sign-flip p-values for explicit block sizes.

    Differences must already be in chronological order and use the convention
    candidate loss minus baseline loss. A final incomplete block is retained.
    Exact enumeration is used up to exact_block_limit blocks; larger families
    of sign patterns use deterministic Monte Carlo with a +1 correction.
    """
    values = tuple(float(value) for value in differences)
    if not values:
        raise ValueError("differences must not be empty")
    if any(not math.isfinite(value) for value in values):
        raise ValueError("differences must all be finite")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")
    if isinstance(exact_block_limit, bool) or not isinstance(exact_block_limit, int) or exact_block_limit < 1:
        raise ValueError("exact_block_limit must be a positive integer")
    if isinstance(monte_carlo_draws, bool) or not isinstance(monte_carlo_draws, int) or monte_carlo_draws < 1:
        raise ValueError("monte_carlo_draws must be a positive integer")

    lengths = tuple(block_lengths)
    if not lengths:
        raise ValueError("at least one block length is required")
    if any(isinstance(length, bool) or not isinstance(length, int) or length < 1 for length in lengths):
        raise ValueError("block lengths must be positive integers")
    if len(set(lengths)) != len(lengths):
        raise ValueError("block lengths must be unique")

    rows = []
    for length in lengths:
        block_sums = tuple(
            sum(values[start:start + length])
            for start in range(0, len(values), length)
        )
        count = len(block_sums)
        observed = abs(sum(block_sums) / len(values))
        tolerance = 1e-12
        if count <= exact_block_limit:
            extreme = 0
            total = 1 << count
            for mask in range(total):
                statistic = abs(sum(
                    value if (mask >> index) & 1 else -value
                    for index, value in enumerate(block_sums)
                ) / len(values))
                if statistic >= observed - tolerance:
                    extreme += 1
            p_value = extreme / total
            method = "exact"
            draws = total
        else:
            rng = random.Random(f"{seed}:{length}")
            extreme = 0
            for _ in range(monte_carlo_draws):
                statistic = abs(sum(
                    value if rng.getrandbits(1) else -value
                    for value in block_sums
                ) / len(values))
                if statistic >= observed - tolerance:
                    extreme += 1
            p_value = (extreme + 1) / (monte_carlo_draws + 1)
            method = "monte_carlo"
            draws = monte_carlo_draws
        rows.append({
            "block_length": length,
            "block_count": count,
            "final_partial_block_rows": len(values) % length or (length if len(values) else 0),
            "raw_p_value": p_value,
            "observed_absolute_mean_loss_delta": observed,
            "method": method,
            "draws": draws,
        })

    return {
        "status": "exploratory_sensitivity_only",
        "not_preregistered_primary_test": True,
        "row_count": len(values),
        "block_sensitivity": rows,
        "limitations": [
            "Caller-selected block lengths are exploratory and are not evidence that a block length is valid.",
            "The sign-flip test assumes exchangeability or symmetry of block-level signs under the null.",
            "Chronological grouping does not necessarily capture league, season, team, or overlapping temporal dependence.",
            "These diagnostics must not replace a preregistered primary test after holdout access.",
        ],
    }
