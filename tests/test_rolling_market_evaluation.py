from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.validation.rolling_market_evaluation import (
    MarketEvaluationOrigin,
    evaluate_rolling_market_origins,
)

BASE = datetime(2025, 1, 1, tzinfo=timezone.utc)


def make_origin(index: int, *, count: int = 24):
    labels = [i % 2 for i in range(count)]
    rows = [[0.8, 0.2] if label == 0 else [0.2, 0.8] for label in labels]
    test_start = BASE + timedelta(days=100 + index * 40)
    test_end = test_start + timedelta(days=30)
    return MarketEvaluationOrigin(
        calibration_labels=labels,
        calibration_probabilities=rows,
        test_labels=labels,
        test_probabilities=rows,
        calibration_end_utc=test_start - timedelta(days=1),
        test_start_utc=test_start,
        test_end_utc=test_end,
    )


def test_evaluates_independent_calibration_for_three_non_overlapping_origins():
    result = evaluate_rolling_market_origins(
        "over_2_5", [make_origin(0), make_origin(1), make_origin(2)]
    )
    assert result["origin_count"] == 3
    assert result["total_test_sample_size"] == 72
    assert result["market"]["market_id"] == "over_2_5"
    assert len(result["origins"]) == 3
    assert set(result["origin_delta_stability"]) == {
        "log_loss", "brier_score", "accuracy"
    }


def test_rejects_too_few_origins():
    with pytest.raises(ValueError, match="at least 3 rolling origins"):
        evaluate_rolling_market_origins("over_2_5", [make_origin(0), make_origin(1)])


def test_rejects_overlapping_test_windows():
    first = make_origin(0)
    second = make_origin(1)
    overlapping = MarketEvaluationOrigin(
        calibration_labels=second.calibration_labels,
        calibration_probabilities=second.calibration_probabilities,
        test_labels=second.test_labels,
        test_probabilities=second.test_probabilities,
        calibration_end_utc=first.test_end_utc - timedelta(days=1),
        test_start_utc=first.test_end_utc,
        test_end_utc=second.test_end_utc,
    )
    with pytest.raises(ValueError, match="strictly chronological and non-overlapping"):
        evaluate_rolling_market_origins("over_2_5", [first, overlapping, make_origin(2)])


def test_rejects_event_set_markets():
    origins = [make_origin(0), make_origin(1), make_origin(2)]
    with pytest.raises(ValueError, match="mutually exclusive"):
        evaluate_rolling_market_origins("double_chance", origins)


def test_rejects_market_outcome_width_mismatch():
    origin = make_origin(0)
    bad_rows = [[0.2, 0.3, 0.5] for _ in origin.test_labels]
    bad = MarketEvaluationOrigin(
        calibration_labels=origin.calibration_labels,
        calibration_probabilities=origin.calibration_probabilities,
        test_labels=origin.test_labels,
        test_probabilities=bad_rows,
        calibration_end_utc=origin.calibration_end_utc,
        test_start_utc=origin.test_start_utc,
        test_end_utc=origin.test_end_utc,
    )
    with pytest.raises(ValueError, match="must contain 2 outcomes"):
        evaluate_rolling_market_origins("over_2_5", [bad, make_origin(1), make_origin(2)])
