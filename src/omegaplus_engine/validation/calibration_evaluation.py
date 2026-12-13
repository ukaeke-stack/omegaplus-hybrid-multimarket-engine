"""Chronology-checked fitting and untouched-test evaluation of temperature scaling."""
from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime, timezone

from omegaplus_engine.validation.calibration import TemperatureScaler


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _metrics(labels: Sequence[int], rows: Sequence[Sequence[float]]) -> dict:
    if not labels or len(labels) != len(rows):
        raise ValueError("test labels and probability rows must have equal non-zero length")
    class_count = len(rows[0])
    losses, briers, correct = [], [], 0
    for index, (label, row) in enumerate(zip(labels, rows, strict=True)):
        if isinstance(label, bool) or not isinstance(label, int) or not 0 <= label < class_count:
            raise ValueError(f"test_labels[{index}] is outside the class range")
        if len(row) != class_count:
            raise ValueError(f"test_probabilities[{index}] has inconsistent class count")
        values = [float(value) for value in row]
        if any(not math.isfinite(value) or not 0 <= value <= 1 for value in values):
            raise ValueError("test probabilities must be finite values in [0, 1]")
        if not math.isclose(sum(values), 1.0, rel_tol=0.0, abs_tol=1e-8):
            raise ValueError(f"test_probabilities[{index}] must sum to one")
        losses.append(-math.log(max(1e-15, values[label])))
        briers.append(sum((value - float(class_index == label)) ** 2
                          for class_index, value in enumerate(values)))
        correct += int(max(range(class_count), key=values.__getitem__) == label)
    count = len(labels)
    return {
        "sample_size": count,
        "class_count": class_count,
        "log_loss": sum(losses) / count,
        "brier_score": sum(briers) / count,
        "accuracy": correct / count,
    }


def evaluate_temperature_calibration(
    calibration_labels: Sequence[int],
    calibration_probabilities: Sequence[Sequence[float]],
    test_labels: Sequence[int],
    test_probabilities: Sequence[Sequence[float]],
    *,
    calibration_end_utc: datetime,
    test_start_utc: datetime,
    minimum_calibration_samples: int = 20,
) -> dict:
    """Fit on an earlier block; score raw and calibrated predictions on later data.

    Test labels are used only for final scoring, never for temperature fitting.
    Caller-supplied date boundaries do not replace point-in-time data provenance.
    """
    calibration_end = _utc(calibration_end_utc, "calibration_end_utc")
    test_start = _utc(test_start_utc, "test_start_utc")
    if calibration_end >= test_start:
        raise ValueError("calibration period must end strictly before the test period starts")
    if not test_labels or not test_probabilities:
        raise ValueError("test labels and probabilities must not be empty")

    scaler = TemperatureScaler.fit(
        calibration_labels,
        calibration_probabilities,
        minimum_samples=minimum_calibration_samples,
    )
    raw = _metrics(test_labels, test_probabilities)
    calibrated_rows = scaler.transform(test_probabilities)
    calibrated = _metrics(test_labels, calibrated_rows)
    return {
        "method": "chronology_checked_temperature_scaling",
        "calibration_end_utc": calibration_end.isoformat(),
        "test_start_utc": test_start.isoformat(),
        "calibration_sample_size": scaler.calibration_sample_size,
        "test_sample_size": len(test_labels),
        "temperature": scaler.temperature,
        "raw_test_metrics": raw,
        "calibrated_test_metrics": calibrated,
        "calibrated_minus_raw": {
            key: calibrated[key] - raw[key]
            for key in ("log_loss", "brier_score", "accuracy")
        },
        "interpretation": (
            "Negative log-loss and Brier deltas indicate lower error on this test block. "
            "They do not establish future performance or profitability."
        ),
        "limitations": [
            "Date boundaries are caller-supplied and not independently verified.",
            "Feature and result availability provenance must be audited separately.",
            "One test block is insufficient for release approval; repeat across rolling origins.",
        ],
    }
