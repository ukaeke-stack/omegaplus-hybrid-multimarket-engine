"""Proper scoring rules and calibration summaries for held-out forecasts.

These functions evaluate already-generated probabilities. They do not fit models,
choose thresholds, tune parameters, or permit test-set feedback into training.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

_EPSILON = 1e-15


def _probability(value: Any, *, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite probability in [0, 1]")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be a finite probability in [0, 1]") from exc
    if not math.isfinite(result) or not 0.0 <= result <= 1.0:
        raise ValueError(f"{name} must be a finite probability in [0, 1]")
    return result


def binary_probability_metrics(
    outcomes: Sequence[int | bool],
    probabilities: Sequence[float],
    *,
    calibration_bins: int = 10,
) -> dict[str, Any]:
    """Return binary log loss, Brier score and equal-width reliability bins."""
    if len(outcomes) != len(probabilities):
        raise ValueError("outcomes and probabilities must have equal length")
    if not outcomes:
        raise ValueError("at least one observation is required")
    if isinstance(calibration_bins, bool) or not isinstance(calibration_bins, int) or calibration_bins < 1:
        raise ValueError("calibration_bins must be a positive integer")

    actual: list[int] = []
    predicted: list[float] = []
    for index, outcome in enumerate(outcomes):
        if outcome not in (0, 1, False, True):
            raise ValueError(f"outcome at index {index} must be binary (0 or 1)")
        actual.append(int(outcome))
        predicted.append(_probability(probabilities[index], name=f"probability[{index}]"))

    log_loss = -sum(
        y * math.log(max(p, _EPSILON)) + (1 - y) * math.log(max(1.0 - p, _EPSILON))
        for y, p in zip(actual, predicted)
    ) / len(actual)
    brier = sum((p - y) ** 2 for y, p in zip(actual, predicted)) / len(actual)

    bins = []
    for bin_index in range(calibration_bins):
        lower = bin_index / calibration_bins
        upper = (bin_index + 1) / calibration_bins
        members = [
            (y, p) for y, p in zip(actual, predicted)
            if lower <= p < upper or (bin_index == calibration_bins - 1 and p == 1.0)
        ]
        if members:
            bins.append({
                "lower_bound": lower,
                "upper_bound": upper,
                "count": len(members),
                "mean_predicted_probability": sum(p for _, p in members) / len(members),
                "observed_frequency": sum(y for y, _ in members) / len(members),
            })
        else:
            bins.append({
                "lower_bound": lower, "upper_bound": upper, "count": 0,
                "mean_predicted_probability": None, "observed_frequency": None,
            })

    return {
        "observations": len(actual),
        "positive_rate": sum(actual) / len(actual),
        "log_loss": log_loss,
        "brier_score": brier,
        "calibration_bins": bins,
    }


def multiclass_probability_metrics(
    outcomes: Sequence[str],
    probability_rows: Sequence[Mapping[str, float]],
    *,
    labels: Sequence[str],
) -> dict[str, float | int]:
    """Evaluate mutually exclusive outcomes using multiclass log loss and Brier.

    Every row must contain exactly the declared classes and sum to one within
    tolerance. The Brier score is the sum of squared class errors per fixture.
    """
    classes = tuple(labels)
    if len(classes) < 2 or len(set(classes)) != len(classes) or any(not item for item in classes):
        raise ValueError("labels must contain at least two unique non-empty classes")
    if len(outcomes) != len(probability_rows):
        raise ValueError("outcomes and probability_rows must have equal length")
    if not outcomes:
        raise ValueError("at least one observation is required")
    if any(outcome not in classes for outcome in outcomes):
        raise ValueError("every outcome must be one of the declared labels")

    losses = []
    brier_scores = []
    correct = 0
    for index, (outcome, row) in enumerate(zip(outcomes, probability_rows)):
        if set(row) != set(classes):
            raise ValueError(f"probability row {index} must contain exactly the declared labels")
        values = {label: _probability(row[label], name=f"row[{index}][{label}]") for label in classes}
        if not math.isclose(sum(values.values()), 1.0, rel_tol=0.0, abs_tol=1e-6):
            raise ValueError(f"probability row {index} must sum to one")
        losses.append(-math.log(max(values[outcome], _EPSILON)))
        brier_scores.append(sum((values[label] - float(label == outcome)) ** 2 for label in classes))
        if max(classes, key=lambda label: values[label]) == outcome:
            correct += 1

    count = len(outcomes)
    return {
        "observations": count,
        "log_loss": sum(losses) / count,
        "brier_score": sum(brier_scores) / count,
        "accuracy": correct / count,
    }
