from datetime import datetime, timezone, timedelta

import pytest

from omegaplus_engine.validation.calibration_evaluation import (
    evaluate_temperature_calibration,
)


UTC = timezone.utc


def test_calibration_is_fitted_on_earlier_block_and_scored_on_later_holdout():
    calibration_labels = [0] * 10 + [1] * 10
    calibration_probabilities = [[0.9, 0.1] for _ in calibration_labels]
    test_labels = [0, 1, 0, 1]
    test_probabilities = [[0.8, 0.2], [0.2, 0.8], [0.7, 0.3], [0.3, 0.7]]

    result = evaluate_temperature_calibration(
        calibration_labels,
        calibration_probabilities,
        test_labels,
        test_probabilities,
        calibration_end_utc=datetime(2025, 6, 30, tzinfo=UTC),
        test_start_utc=datetime(2025, 7, 1, tzinfo=UTC),
    )

    assert result["method"] == "chronology_checked_temperature_scaling"
    assert result["calibration_sample_size"] == 20
    assert result["test_sample_size"] == 4
    assert result["raw_test_metrics"]["sample_size"] == 4
    assert result["calibrated_test_metrics"]["sample_size"] == 4
    assert set(result["calibrated_minus_raw"]) == {
        "log_loss", "brier_score",
        "top_label_expected_calibration_error",
        "classwise_expected_calibration_error",
    }
    assert "do not establish future performance" in result["interpretation"]


def test_calibration_evaluation_rejects_overlapping_or_reversed_periods():
    with pytest.raises(ValueError, match="strictly before"):
        evaluate_temperature_calibration(
            [0, 1] * 10, [[0.7, 0.3], [0.3, 0.7]] * 10,
            [0, 1], [[0.7, 0.3], [0.3, 0.7]],
            calibration_end_utc=datetime(2025, 7, 1, tzinfo=UTC),
            test_start_utc=datetime(2025, 7, 1, tzinfo=UTC),
        )


def test_calibration_evaluation_requires_timezone_aware_boundaries():
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate_temperature_calibration(
            [0, 1] * 10, [[0.7, 0.3], [0.3, 0.7]] * 10,
            [0, 1], [[0.7, 0.3], [0.3, 0.7]],
            calibration_end_utc=datetime(2025, 6, 30),
            test_start_utc=datetime(2025, 7, 1, tzinfo=UTC),
        )


def test_calibration_evaluation_rejects_empty_test_set():
    with pytest.raises(ValueError, match="test labels"):
        evaluate_temperature_calibration(
            [0, 1] * 10, [[0.7, 0.3], [0.3, 0.7]] * 10,
            [], [],
            calibration_end_utc=datetime(2025, 6, 30, tzinfo=UTC),
            test_start_utc=datetime(2025, 7, 1, tzinfo=UTC),
        )
