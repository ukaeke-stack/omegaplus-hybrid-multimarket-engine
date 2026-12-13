import math

import pytest

from omegaplus_engine.evaluation.metrics import (
    binary_probability_metrics,
    multiclass_probability_metrics,
)


def test_binary_metrics_and_calibration_bins():
    result = binary_probability_metrics([0, 1, 1, 0], [0.1, 0.8, 0.7, 0.4], calibration_bins=5)
    assert result["observations"] == 4
    assert math.isclose(result["brier_score"], (0.01 + 0.04 + 0.09 + 0.16) / 4)
    assert result["log_loss"] > 0
    assert sum(item["count"] for item in result["calibration_bins"]) == 4


def test_binary_perfect_predictions_have_near_zero_loss():
    result = binary_probability_metrics([0, 1], [0.0, 1.0])
    assert result["brier_score"] == 0
    assert result["log_loss"] < 1e-12


@pytest.mark.parametrize(
    "outcomes, probabilities",
    [([1], []), ([], []), ([2], [0.5]), ([1], [1.1]), ([0], [float("nan")])],
)
def test_binary_invalid_inputs_rejected(outcomes, probabilities):
    with pytest.raises(ValueError):
        binary_probability_metrics(outcomes, probabilities)


def test_multiclass_metrics():
    result = multiclass_probability_metrics(
        ["home", "draw", "away"],
        [
            {"home": 0.8, "draw": 0.1, "away": 0.1},
            {"home": 0.2, "draw": 0.6, "away": 0.2},
            {"home": 0.1, "draw": 0.2, "away": 0.7},
        ],
        labels=["home", "draw", "away"],
    )
    assert result["observations"] == 3
    assert result["accuracy"] == 1
    assert result["log_loss"] > 0
    assert result["brier_score"] > 0


@pytest.mark.parametrize(
    "rows",
    [
        [{"home": 0.8, "draw": 0.1, "away": 0.2}],
        [{"home": 0.8, "draw": 0.2}],
        [{"home": 1.1, "draw": 0.0, "away": 0.0}],
    ],
)
def test_multiclass_invalid_probability_rows_rejected(rows):
    with pytest.raises(ValueError):
        multiclass_probability_metrics(["home"], rows, labels=["home", "draw", "away"])
