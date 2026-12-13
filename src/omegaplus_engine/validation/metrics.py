"""Leakage-agnostic probability metrics for held-out market predictions.

Inputs must be predictions generated from a frozen model on a declared
validation/test period. These functions do not perform model fitting or select
thresholds on behalf of callers.
"""
from __future__ import annotations

import math
from collections.abc import Sequence


def _probability(value: float, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite probability in [0, 1]")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be a finite probability in [0, 1]") from exc
    if not math.isfinite(result) or not 0.0 <= result <= 1.0:
        raise ValueError(f"{name} must be a finite probability in [0, 1]")
    return result


def _binary_inputs(y_true: Sequence[int], probabilities: Sequence[float]):
    if len(y_true) != len(probabilities) or not y_true:
        raise ValueError("y_true and probabilities must have the same non-zero length")
    labels, probs = [], []
    for index, (label, probability) in enumerate(zip(y_true, probabilities, strict=True)):
        if isinstance(label, bool) or label not in (0, 1):
            raise ValueError(f"y_true[{index}] must be 0 or 1")
        labels.append(int(label))
        probs.append(_probability(probability, f"probabilities[{index}]"))
    return labels, probs


def binary_classification_metrics(
    y_true: Sequence[int],
    probabilities: Sequence[float],
    *,
    threshold: float = 0.5,
    calibration_bins: int = 10,
) -> dict:
    """Return proper scoring rules, threshold metrics, and reliability bins."""
    labels, probs = _binary_inputs(y_true, probabilities)
    cutoff = _probability(threshold, "threshold")
    if isinstance(calibration_bins, bool) or not isinstance(calibration_bins, int) or calibration_bins < 1:
        raise ValueError("calibration_bins must be a positive integer")

    epsilon, n = 1e-15, len(labels)
    clipped = [min(1.0 - epsilon, max(epsilon, p)) for p in probs]
    log_loss = -sum(y * math.log(p) + (1 - y) * math.log(1 - p)
                    for y, p in zip(labels, clipped, strict=True)) / n
    brier = sum((p - y) ** 2 for y, p in zip(labels, probs, strict=True)) / n
    predicted = [int(p >= cutoff) for p in probs]
    tp = sum(y == 1 and p == 1 for y, p in zip(labels, predicted, strict=True))
    fp = sum(y == 0 and p == 1 for y, p in zip(labels, predicted, strict=True))
    fn = sum(y == 1 and p == 0 for y, p in zip(labels, predicted, strict=True))
    tn = n - tp - fp - fn

    bins, ece = [], 0.0
    for index in range(calibration_bins):
        lower, upper = index / calibration_bins, (index + 1) / calibration_bins
        members = [(y, p) for y, p in zip(labels, probs, strict=True)
                   if lower <= p < upper or (index == calibration_bins - 1 and p == 1.0)]
        if not members:
            continue
        mean_probability = sum(p for _, p in members) / len(members)
        observed_rate = sum(y for y, _ in members) / len(members)
        ece += len(members) / n * abs(mean_probability - observed_rate)
        bins.append({"lower_bound": lower, "upper_bound": upper, "count": len(members),
                     "mean_predicted_probability": mean_probability,
                     "observed_rate": observed_rate})

    return {
        "sample_size": n,
        "positive_rate": sum(labels) / n,
        "threshold": cutoff,
        "accuracy": (tp + tn) / n,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "log_loss": log_loss,
        "brier_score": brier,
        "expected_calibration_error": ece,
        "confusion_matrix": {"true_positive": tp, "false_positive": fp,
                             "false_negative": fn, "true_negative": tn},
        "calibration_bins": bins,
    }


def multiclass_metrics(y_true: Sequence[int], probabilities: Sequence[Sequence[float]]) -> dict:
    """Return multiclass log loss, Brier score, and accuracy."""
    if not y_true or len(y_true) != len(probabilities):
        raise ValueError("y_true and probabilities must have the same non-zero length")
    class_count = len(probabilities[0])
    if class_count < 2:
        raise ValueError("at least two classes are required")
    epsilon, losses, briers, correct = 1e-15, [], [], 0
    for row_index, (label, row) in enumerate(zip(y_true, probabilities, strict=True)):
        if isinstance(label, bool) or not isinstance(label, int) or not 0 <= label < class_count:
            raise ValueError(f"y_true[{row_index}] is outside the class range")
        if len(row) != class_count:
            raise ValueError(f"probabilities[{row_index}] has inconsistent class count")
        values = [_probability(p, f"probabilities[{row_index}]") for p in row]
        if not math.isclose(sum(values), 1.0, rel_tol=0.0, abs_tol=1e-8):
            raise ValueError(f"probabilities[{row_index}] must sum to 1")
        losses.append(-math.log(max(epsilon, values[label])))
        briers.append(sum((p - int(i == label)) ** 2 for i, p in enumerate(values)))
        correct += int(max(range(class_count), key=values.__getitem__) == label)
    n = len(y_true)
    return {"sample_size": n, "class_count": class_count, "accuracy": correct / n,
            "log_loss": sum(losses) / n, "brier_score": sum(briers) / n}
