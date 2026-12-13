"""Chronology-checked evaluation of multiclass probability calibration."""

from __future__ import annotations

from datetime import datetime, timezone
from collections.abc import Sequence

from omegaplus_engine.validation.calibration import TemperatureScaler
from omegaplus_engine.validation.metrics import multiclass_metrics


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def evaluate_temperature_calibration(
    calibration_labels: Sequence[int],
    calibration_probabilities: Sequence[Sequence[float]],
    test_labels: Sequence[int],
    test_probabilities: Sequence[Sequence[float]],
    *,
    calibration_end_utc: datetime,
    test_start_utc: datetime,
    minimum_calibration_samples: int = 20,
    calibration_bins: int = 10,
) -> dict:
    """Fit only on an earlier calibration block and compare on a later test block.

    The explicit temporal boundary check prevents accidental evaluation where
    the declared calibration period overlaps or follows the test period.
    Callers remain responsible for truthful period metadata and point-in-time
    feature provenance. No test labels are passed into the scaler fitter.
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
    raw_metrics = multiclass_metrics(
        test_labels, test_probabilities, calibration_bins=calibration_bins
    )
    calibrated_probabilities = scaler.transform(test_probabilities)
    calibrated_metrics = multiclass_metrics(
        test_labels, calibrated_probabilities, calibration_bins=calibration_bins
    )
    return {
        "method": "chronology_checked_temperature_scaling",
        "calibration_end_utc": calibration_end.isoformat(),
        "test_start_utc": test_start.isoformat(),
        "calibration_sample_size": scaler.calibration_sample_size,
        "test_sample_size": len(test_labels),
        "temperature": scaler.temperature,
        "raw_test_metrics": raw_metrics,
        "calibrated_test_metrics": calibrated_metrics,
        "calibrated_minus_raw": {
            "log_loss": calibrated_metrics["log_loss"] - raw_metrics["log_loss"],
            "brier_score": calibrated_metrics["brier_score"] - raw_metrics["brier_score"],
            "top_label_expected_calibration_error": (
                calibrated_metrics["top_label_expected_calibration_error"]
                - raw_metrics["top_label_expected_calibration_error"]
            ),
            "classwise_expected_calibration_error": (
                calibrated_metrics["classwise_expected_calibration_error"]
                - raw_metrics["classwise_expected_calibration_error"]
            ),
        },
        "interpretation": (
            "Negative score deltas indicate lower error on this test block; "
            "they do not establish future performance or profitability."
        ),
        "limitations": [
            "Chronological boundary metadata is supplied by the caller and is not independently verified.",
            "Calibration and test feature provenance must be audited separately.",
            "A single test block may be noisy; repeat across rolling-origin periods before approval.",
        ],
    }
