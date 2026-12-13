import math

import pytest

from omegaplus_engine.validation.calibration import TemperatureScaler


def test_temperature_scaler_softens_overconfident_calibration_predictions():
    labels = [0] * 10 + [1] * 10
    probabilities = [[0.9, 0.1] for _ in labels]
    scaler = TemperatureScaler.fit(labels, probabilities)

    assert scaler.calibration_sample_size == 20
    assert scaler.class_count == 2
    assert scaler.temperature > 1.0
    transformed = scaler.transform([[0.9, 0.1], [0.2, 0.8]])
    assert transformed[0][0] < 0.9
    assert all(sum(row) == pytest.approx(1.0) for row in transformed)


def test_temperature_scaler_is_immutable_and_does_not_change_input():
    labels = [0, 1] * 10
    probabilities = [[0.7, 0.3], [0.3, 0.7]] * 10
    original = [row[:] for row in probabilities]
    scaler = TemperatureScaler.fit(labels, probabilities)
    transformed = scaler.transform(probabilities)

    assert probabilities == original
    assert len(transformed) == len(probabilities)
    with pytest.raises((AttributeError, TypeError)):
        scaler.temperature = 2.0


def test_temperature_one_preserves_probabilities():
    scaler = TemperatureScaler(temperature=1.0, class_count=3, calibration_sample_size=20)
    rows = [[0.7, 0.2, 0.1], [0.05, 0.15, 0.8]]
    transformed = scaler.transform(rows)\n    for actual, expected in zip(transformed, rows, strict=True):\n        assert actual == pytest.approx(expected)


def test_temperature_scaler_requires_minimum_calibration_sample():
    with pytest.raises(ValueError, match="calibration rows"):
        TemperatureScaler.fit([0, 1], [[0.8, 0.2], [0.2, 0.8]])


@pytest.mark.parametrize("labels, probabilities", [
    ([0], [[0.8, 0.2]]),
    ([0] * 20, [[0.8, 0.2]] * 19),
    ([2] * 20, [[0.8, 0.2]] * 20),
    ([0] * 20, [[0.4, 0.4]] * 20),
    ([0] * 20, [[float("nan"), 1.0]] * 20),
])
def test_temperature_scaler_rejects_invalid_fit_data(labels, probabilities):
    with pytest.raises(ValueError):
        TemperatureScaler.fit(labels, probabilities)


def test_temperature_scaler_rejects_invalid_transform_rows():
    scaler = TemperatureScaler(temperature=1.0, class_count=2, calibration_sample_size=20)
    with pytest.raises(ValueError):
        scaler.transform([[0.6, 0.6]])
    with pytest.raises(ValueError):
        scaler.transform([[0.5]])
