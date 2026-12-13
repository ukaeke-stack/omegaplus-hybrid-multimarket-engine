import math

import pytest

from omegaplus_engine.validation.metrics import binary_classification_metrics, multiclass_metrics


def test_binary_metrics_and_calibration_bins():
    result = binary_classification_metrics([0, 1, 1, 0], [0.1, 0.8, 0.6, 0.4], calibration_bins=4)
    assert result["sample_size"] == 4
    assert result["accuracy"] == 1.0
    assert result["precision"] == 1.0
    assert result["recall"] == 1.0
    assert result["brier_score"] == pytest.approx(0.0925)
    assert result["log_loss"] > 0
    assert result["expected_calibration_error"] >= 0
    assert sum(item["count"] for item in result["calibration_bins"]) == 4


def test_binary_metrics_handles_missing_positive_predictions():
    result = binary_classification_metrics([0, 0], [0.2, 0.3])
    assert result["precision"] is None
    assert result["recall"] is None


@pytest.mark.parametrize("labels, probabilities", [
    ([], []), ([0], [0.5, 0.5]), ([2], [[0.5, 0.5]]),
    ([0], [[0.2, 0.2]]), ([0], [[float("nan"), 1.0]]),
])
def test_multiclass_rejects_invalid_inputs(labels, probabilities):
    with pytest.raises(ValueError):
        multiclass_metrics(labels, probabilities)


def test_multiclass_metrics():
    result = multiclass_metrics([0, 2], [[0.8, 0.1, 0.1], [0.1, 0.2, 0.7]])
    assert result["accuracy"] == 1.0
    assert result["log_loss"] == pytest.approx(-math.log(0.8) / 2 - math.log(0.7) / 2)
    assert result["brier_score"] == pytest.approx(0.10)
