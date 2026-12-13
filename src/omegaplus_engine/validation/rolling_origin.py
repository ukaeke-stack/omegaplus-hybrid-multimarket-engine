"""Rolling-origin evaluation across independent chronological market windows."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from statistics import fmean, median

from omegaplus_engine.validation.market_calibration import evaluate_market_calibration


@dataclass(frozen=True, slots=True)
class MarketCalibrationWindow:
    """Forecasts and explicit time boundaries for one calibration/test window."""

    window_id: str
    calibration_labels: Sequence[int]
    calibration_probabilities: Sequence[Sequence[float]]
    test_labels: Sequence[int]
    test_probabilities: Sequence[Sequence[float]]
    calibration_end_utc: datetime
    test_start_utc: datetime
    test_end_utc: datetime


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def evaluate_market_calibration_rolling_origin(
    market_id: str,
    windows: Sequence[MarketCalibrationWindow],
    *,
    minimum_windows: int = 2,
    minimum_calibration_samples: int = 20,
    calibration_bins: int = 10,
) -> dict:
    """Evaluate one market repeatedly on sequential, non-overlapping test windows.

    Each window fits its own temperature scaler on that window's earlier
    calibration block. Test blocks must be strictly ordered and non-overlapping.
    This function reports descriptive cross-window summaries; it does not
    approve a market or infer profitability.
    """
    if isinstance(minimum_windows, bool) or not isinstance(minimum_windows, int) or minimum_windows < 2:
        raise ValueError("minimum_windows must be an integer of at least 2")
    if len(windows) < minimum_windows:
        raise ValueError(f"at least {minimum_windows} chronological windows are required")

    seen_ids: set[str] = set()
    results = []
    market_metadata = None
    previous_test_end = None
    for index, window in enumerate(windows):
        if not isinstance(window, MarketCalibrationWindow):
            raise ValueError(f"windows[{index}] must be a MarketCalibrationWindow")
        if not window.window_id or window.window_id in seen_ids:
            raise ValueError("window_id values must be non-empty and unique")
        seen_ids.add(window.window_id)
        calibration_end = _utc(window.calibration_end_utc, f"windows[{index}].calibration_end_utc")
        test_start = _utc(window.test_start_utc, f"windows[{index}].test_start_utc")
        test_end = _utc(window.test_end_utc, f"windows[{index}].test_end_utc")
        if calibration_end >= test_start:
            raise ValueError(f"windows[{index}] calibration period must end before its test period")
        if test_start > test_end:
            raise ValueError(f"windows[{index}] test_start_utc must not follow test_end_utc")
        if previous_test_end is not None and test_start <= previous_test_end:
            raise ValueError("test windows must be chronological and non-overlapping")
        previous_test_end = test_end

        evaluated = evaluate_market_calibration(
            market_id,
            window.calibration_labels,
            window.calibration_probabilities,
            window.test_labels,
            window.test_probabilities,
            calibration_end_utc=calibration_end,
            test_start_utc=test_start,
            minimum_calibration_samples=minimum_calibration_samples,
            calibration_bins=calibration_bins,
        )
        if market_metadata is None:
            market_metadata = evaluated["market"]
        results.append({
            "window_id": window.window_id,
            "test_start_utc": test_start.isoformat(),
            "test_end_utc": test_end.isoformat(),
            "test_sample_size": evaluated["test_sample_size"],
            "temperature": evaluated["temperature"],
            "raw_test_metrics": evaluated["raw_test_metrics"],
            "calibrated_test_metrics": evaluated["calibrated_test_metrics"],
            "calibrated_minus_raw": evaluated["calibrated_minus_raw"],
        })

    metric_names = (
        "log_loss",
        "brier_score",
        "top_label_expected_calibration_error",
        "classwise_expected_calibration_error",
    )
    summary = {}
    for metric in metric_names:
        deltas = [row["calibrated_minus_raw"][metric] for row in results]
        summary[metric] = {
            "mean_delta": fmean(deltas),
            "median_delta": median(deltas),
            "improved_windows": sum(delta < 0 for delta in deltas),
            "worsened_windows": sum(delta > 0 for delta in deltas),
            "unchanged_windows": sum(delta == 0 for delta in deltas),
        }

    return {
        "method": "rolling_origin_market_temperature_calibration",
        "market": market_metadata,
        "window_count": len(results),
        "total_test_samples": sum(row["test_sample_size"] for row in results),
        "windows": results,
        "cross_window_summary": summary,
        "approval_status": "not_assessed",
        "limitations": [
            "Each window's timestamps and feature provenance are supplied by the caller.",
            "Windows use independent calibration fits; this is not a continuously updated production calibration service.",
            "Cross-window averages can conceal competition, season, or market-line differences.",
            "No result establishes betting profitability or future performance.",
        ],
    }
