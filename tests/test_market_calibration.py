from datetime import datetime, timezone

import pytest

from omegaplus_engine.validation.market_calibration import evaluate_market_calibration


CALIBRATION_END = datetime(2025, 6, 30, tzinfo=timezone.utc)
TEST_START = datetime(2025, 7, 1, tzinfo=timezone.utc)


def _binary_rows(count=24):
    labels = [index % 2 for index in range(count)]
    probabilities = [[0.8, 0.2] if label == 0 else [0.2, 0.8] for label in labels]
    return labels, probabilities


def test_evaluates_binary_market_with_catalogue_outcomes():
    labels, probabilities = _binary_rows()
    result = evaluate_market_calibration(
        "over_2_5", labels, probabilities, labels, probabilities,
        calibration_end_utc=CALIBRATION_END,
        test_start_utc=TEST_START,
    )
    assert result["market"]["market_id"] == "over_2_5"
    assert result["market"]["outcomes"] == ["over", "under"]
    assert result["calibration_sample_size"] == 24
    assert result["test_sample_size"] == 24
    assert "log_loss" in result["raw_test_metrics"]


def test_rejects_wrong_probability_width_for_market():
    labels, probabilities = _binary_rows()
    wrong = [[0.2, 0.3, 0.5] for _ in labels]
    with pytest.raises(ValueError, match="must contain 2 outcomes"):
        evaluate_market_calibration(
            "over_2_5", labels, wrong, labels, probabilities,
            calibration_end_utc=CALIBRATION_END,
            test_start_utc=TEST_START,
        )


def test_rejects_overlapping_event_set_market():
    labels, probabilities = _binary_rows()
    with pytest.raises(ValueError, match="mutually exclusive"):
        evaluate_market_calibration(
            "double_chance", labels, probabilities, labels, probabilities,
            calibration_end_utc=CALIBRATION_END,
            test_start_utc=TEST_START,
        )


def test_evaluates_three_way_market_schema():
    labels = [index % 3 for index in range(24)]
    probabilities = [
        [0.8, 0.1, 0.1] if label == 0 else
        [0.1, 0.8, 0.1] if label == 1 else
        [0.1, 0.1, 0.8]
        for label in labels
    ]
    result = evaluate_market_calibration(
        "match_result_1x2", labels, probabilities, labels, probabilities,
        calibration_end_utc=CALIBRATION_END,
        test_start_utc=TEST_START,
    )
    assert result["market"]["outcomes"] == ["home", "draw", "away"]
    assert result["raw_test_metrics"]["class_count"] == 3
