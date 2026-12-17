import pytest

from omegaplus_engine.learning.inference_calibration import (
    simulate_cluster_inference_calibration,
)


def test_calibration_simulation_is_deterministic_and_reproducible():
    kwargs = dict(
        repetitions=40, cluster_count=12, mean_cluster_size=5,
        bootstrap_iterations=100, permutation_iterations=100, seed=17,
    )
    first = simulate_cluster_inference_calibration(**kwargs)
    second = simulate_cluster_inference_calibration(**kwargs)
    assert first == second
    assert len(first["report_fingerprint"]) == 64
    assert first["model_performance_evidence"] is False


def test_null_simulation_reports_type_one_error_and_interval_coverage():
    report = simulate_cluster_inference_calibration(
        repetitions=60, cluster_count=16, mean_cluster_size=6,
        bootstrap_iterations=100, permutation_iterations=100, seed=22,
    )
    assert 0 <= report["empirical_rejection_rate"] <= 1
    assert 0 <= report["empirical_interval_coverage"] <= 1
    assert report["true_improvement"] == 0


def test_unequal_cluster_size_scenario_is_supported():
    report = simulate_cluster_inference_calibration(
        repetitions=20, cluster_count=10, mean_cluster_size=4,
        size_imbalance=1.2, bootstrap_iterations=100,
        permutation_iterations=100, seed=23,
    )
    assert report["size_imbalance"] == 1.2
    assert report["mean_interval_width"] >= 0


@pytest.mark.parametrize("kwargs", [
    {"repetitions": 0},
    {"cluster_count": 1},
    {"mean_cluster_size": 0},
    {"bootstrap_iterations": 99},
    {"permutation_iterations": 99},
    {"size_imbalance": 4},
    {"cluster_sd": -0.1},
    {"seed": True},
])
def test_rejects_invalid_calibration_configuration(kwargs):
    with pytest.raises(ValueError):
        simulate_cluster_inference_calibration(**kwargs)


@pytest.mark.parametrize("distribution", [
    "gaussian",
    "centered_exponential",
    "student_t",
])
def test_supported_cluster_shock_distributions_are_reproducible(distribution):
    kwargs = dict(
        repetitions=8, cluster_count=8, mean_cluster_size=4,
        cluster_shock_distribution=distribution,
        bootstrap_iterations=100, permutation_iterations=100, seed=81,
    )
    first = simulate_cluster_inference_calibration(**kwargs)
    second = simulate_cluster_inference_calibration(**kwargs)
    assert first == second
    assert first["cluster_shock_distribution"] == distribution
    assert distribution in first["data_generating_process"]


def test_cluster_shock_distribution_rejects_invalid_configuration():
    with pytest.raises(ValueError):
        simulate_cluster_inference_calibration(
            cluster_shock_distribution="cauchy",
            repetitions=2, bootstrap_iterations=100, permutation_iterations=100,
        )
    with pytest.raises(ValueError):
        simulate_cluster_inference_calibration(
            student_t_degrees_freedom=2,
            repetitions=2, bootstrap_iterations=100, permutation_iterations=100,
        )
