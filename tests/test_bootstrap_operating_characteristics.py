import pytest

from omegaplus_engine.learning.bootstrap_operating_characteristics import (
    simulate_cluster_bootstrap_operating_characteristics,
)


SIZES = [2, 3, 4, 5, 6] * 6


def run(effect, seed=33033):
    return simulate_cluster_bootstrap_operating_characteristics(
        SIZES,
        effect=effect,
        cluster_standard_deviation=0.30,
        fixture_standard_deviation=0.45,
        repetitions=120,
        bootstrap_iterations=300,
        confidence_level=0.90,
        seed=seed,
    )


def test_null_simulation_has_reasonable_coverage_and_false_positive_rate():
    result = run(0.0)
    assert 0.70 <= result["coverage_rate"] <= 0.99
    assert result["positive_detection_rate"] <= 0.15
    assert result["real_data_validation"] is False
    assert result["production_authorized"] is False


def test_positive_effect_has_higher_detection_rate_than_null():
    null = run(0.0, seed=33034)
    alternative = run(0.18, seed=33035)
    assert alternative["positive_detection_rate"] > null["positive_detection_rate"]
    assert alternative["positive_detection_rate"] >= 0.55


def test_simulation_is_reproducible_for_identical_inputs():
    assert run(0.0, seed=33036) == run(0.0, seed=33036)


def test_rejects_too_few_clusters():
    with pytest.raises(ValueError, match="at least 20"):
        simulate_cluster_bootstrap_operating_characteristics(
            [2] * 19,
            effect=0.1,
            cluster_standard_deviation=0.2,
            fixture_standard_deviation=0.3,
        )


def test_rejects_invalid_cluster_sizes():
    with pytest.raises(ValueError, match="positive integers"):
        simulate_cluster_bootstrap_operating_characteristics(
            [2] * 19 + [True],
            effect=0.1,
            cluster_standard_deviation=0.2,
            fixture_standard_deviation=0.3,
        )


def test_rejects_non_finite_simulation_parameters():
    with pytest.raises(ValueError, match="finite"):
        simulate_cluster_bootstrap_operating_characteristics(
            SIZES,
            effect=float("nan"),
            cluster_standard_deviation=0.2,
            fixture_standard_deviation=0.3,
        )


def test_rejects_insufficient_simulation_iterations():
    with pytest.raises(ValueError, match="repetitions"):
        simulate_cluster_bootstrap_operating_characteristics(
            SIZES,
            effect=0.1,
            cluster_standard_deviation=0.2,
            fixture_standard_deviation=0.3,
            repetitions=20,
        )
