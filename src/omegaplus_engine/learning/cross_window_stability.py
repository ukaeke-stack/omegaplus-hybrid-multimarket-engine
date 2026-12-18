"""Chronological cross-window stability diagnostics.

Each value is a sequence of paired per-observation loss deltas
(candidate loss minus reference loss) within one chronological window.
Negative values favor the candidate. The function summarizes consistency
across windows; it does not establish statistical significance or approve
a model.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence


def cross_window_stability_profile(
    window_loss_deltas: Mapping[str, Sequence[float]],
) -> dict[str, object]:
    """Summarize candidate-vs-reference loss behavior across ordered windows.

    Mapping insertion order is treated as chronological order and preserved
    in the output. Each window must contain at least one finite numeric delta.
    """
    if not isinstance(window_loss_deltas, Mapping) or not window_loss_deltas:
        raise ValueError("window_loss_deltas must be a non-empty mapping")
    if len(window_loss_deltas) < 2:
        raise ValueError("at least two chronological windows are required")

    summaries: list[dict[str, object]] = []
    means: list[float] = []
    for name, observations in window_loss_deltas.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("window names must be non-empty strings")
        if not isinstance(observations, Sequence) or isinstance(observations, (str, bytes)):
            raise ValueError(f"window {name!r} must contain a numeric sequence")
        values = list(observations)
        if not values:
            raise ValueError(f"window {name!r} must contain at least one observation")
        for value in values:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"window {name!r} contains a non-finite or non-numeric delta")
        mean_delta = math.fsum(values) / len(values)
        means.append(mean_delta)
        summaries.append({
            "window": name,
            "observation_count": len(values),
            "mean_loss_delta": mean_delta,
            "candidate_better": mean_delta < 0.0,
            "tie": mean_delta == 0.0,
        })

    overall_mean = math.fsum(means) / len(means)
    spread = max(means) - min(means)
    variance = math.fsum((value - overall_mean) ** 2 for value in means) / len(means)
    better_count = sum(value < 0.0 for value in means)
    tie_count = sum(value == 0.0 for value in means)
    return {
        "window_count": len(summaries),
        "total_observation_count": sum(item["observation_count"] for item in summaries),
        "windows": summaries,
        "mean_window_loss_delta": overall_mean,
        "window_mean_range": spread,
        "window_mean_stddev": math.sqrt(variance),
        "candidate_better_window_count": better_count,
        "candidate_better_window_fraction": better_count / len(means),
        "tie_window_count": tie_count,
        "direction_consistent": better_count == len(means) or better_count == 0 and tie_count == 0,
        "chronology_source": "mapping_insertion_order",
        "status": "descriptive_only",
        "interpretation": "negative favors candidate; positive favors reference",
    }
