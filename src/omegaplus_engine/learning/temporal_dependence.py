"""Descriptive temporal-dependence diagnostics for ordered holdout loss deltas.

This module estimates within-series autocorrelation and a conservative
initial-positive-sequence effective sample size. It is diagnostic only:
it does not establish stationarity, identify causal dependence, or approve
a model.
"""
from __future__ import annotations

import math
from collections.abc import Sequence


def temporal_dependence_profile(
    ordered_loss_deltas: Sequence[float],
    *,
    max_lag: int = 10,
) -> dict[str, object]:
    """Summarize autocorrelation and approximate effective sample size.

    Autocorrelation uses the same centered sum-of-squares denominator at
    every lag (the common biased sample estimator). Effective sample size
    uses Geyer's initial-positive paired sequence: add rho_(2k-1)+rho_(2k)
    until the first non-positive pair. Values are clipped to [1, n].
    """
    if not isinstance(ordered_loss_deltas, Sequence) or isinstance(
        ordered_loss_deltas, (str, bytes)
    ):
        raise ValueError("ordered_loss_deltas must be a numeric sequence")
    values = list(ordered_loss_deltas)
    if len(values) < 4:
        raise ValueError("at least four ordered observations are required")
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("loss deltas must be finite numeric values")
    if isinstance(max_lag, bool) or not isinstance(max_lag, int) or max_lag < 1:
        raise ValueError("max_lag must be a positive integer")

    n = len(values)
    lag_limit = min(max_lag, n - 1)
    mean = math.fsum(values) / n
    centered = [value - mean for value in values]
    denominator = math.fsum(value * value for value in centered)
    if denominator <= 0.0:
        return {
            "observation_count": n,
            "max_lag": lag_limit,
            "autocorrelations": [None] * lag_limit,
            "effective_sample_size": None,
            "status": "constant_series_no_variation",
            "method": "biased_autocorrelation_initial_positive_sequence",
        }

    correlations = []
    for lag in range(1, lag_limit + 1):
        numerator = math.fsum(
            centered[index] * centered[index - lag]
            for index in range(lag, n)
        )
        correlations.append(numerator / denominator)

    positive_sum = 0.0
    for index in range(0, len(correlations) - 1, 2):
        pair_sum = correlations[index] + correlations[index + 1]
        if pair_sum <= 0.0:
            break
        positive_sum += pair_sum
    ess = n / (1.0 + 2.0 * positive_sum)
    ess = min(float(n), max(1.0, ess))
    return {
        "observation_count": n,
        "max_lag": lag_limit,
        "autocorrelations": correlations,
        "effective_sample_size": ess,
        "status": "estimated",
        "method": "biased_autocorrelation_initial_positive_sequence",
    }
