from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.validation.rolling_origin import (
    MarketCalibrationWindow,
    evaluate_market_calibration_rolling_origin,
)


BASE = datetime(2025, 1, 1, tzinfo=timezone.utc)


def _window(index):
    labels = [i % 2 for i in range(24)]
    probs = [[0.8, 0.2] if label == 0 else [0.2, 0.8] for label in labels]
    calibration_end = BASE + timedelta(days=index * 40 + 20)
    test_start = calibration_end + timedelta(days=1)
    test_end = test_start + timedelta(days=9)
    return MarketCalibrationWindow(
        window_id=f"window-{index}",
        calibration_labels=labels,
        calibration_probabilities=probs,
        test_labels=labels,
        test_probabilities=probs,
        calibration_end_utc=calibration_end,
        test_start_utc=test_start,
        test_end_utc=test_end,
    )


def test_aggregates_independent_chronological_windows():
    result = evaluate_market_calibration_rolling_origin(
        "over_2_5", [_window(0), _window(1), _window(2)]
    )
    assert result["window_count"] == 3
    assert result["total_test_samples"] == 72
    assert result["approval_status"] == "not_assessed"
    assert result["market"]["market_id"] == "over_2_5"
    assert result["cross_window_summary"]["log_loss"]["improved_windows"] >= 0


def test_requires_multiple_windows():
    with pytest.raises(ValueError, match="at least 2"):
        evaluate_market_calibration_rolling_origin("over_2_5", [_window(0)])


def test_rejects_duplicate_window_ids():
    first = _window(0)
    duplicate = MarketCalibrationWindow(
        window_id=first.window_id,
        calibration_labels=first.calibration_labels,
        calibration_probabilities=first.calibration_probabilities,
        test_labels=first.test_labels,
        test_probabilities=first.test_probabilities,
        calibration_end_utc=first.calibration_end_utc + timedelta(days=40),
        test_start_utc=first.test_start_utc + timedelta(days=40),
        test_end_utc=first.test_end_utc + timedelta(days=40),
    )
    with pytest.raises(ValueError, match="unique"):
        evaluate_market_calibration_rolling_origin("over_2_5", [first, duplicate])


def test_rejects_overlapping_test_windows():
    first = _window(0)
    second = _window(1)
    overlapping = MarketCalibrationWindow(
        window_id=second.window_id,
        calibration_labels=second.calibration_labels,
        calibration_probabilities=second.calibration_probabilities,
        test_labels=second.test_labels,
        test_probabilities=second.test_probabilities,
        calibration_end_utc=first.test_start_utc + timedelta(days=3),
        test_start_utc=first.test_start_utc + timedelta(days=4),
        test_end_utc=first.test_end_utc + timedelta(days=4),
    )
    with pytest.raises(ValueError, match="chronological and non-overlapping"):
        evaluate_market_calibration_rolling_origin("over_2_5", [first, overlapping])


def test_rejects_naive_timestamps():
    window = _window(0)
    naive = MarketCalibrationWindow(
        window_id=window.window_id,
        calibration_labels=window.calibration_labels,
        calibration_probabilities=window.calibration_probabilities,
        test_labels=window.test_labels,
        test_probabilities=window.test_probabilities,
        calibration_end_utc=window.calibration_end_utc.replace(tzinfo=None),
        test_start_utc=window.test_start_utc,
        test_end_utc=window.test_end_utc,
    )
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate_market_calibration_rolling_origin("over_2_5", [naive, _window(1)])
