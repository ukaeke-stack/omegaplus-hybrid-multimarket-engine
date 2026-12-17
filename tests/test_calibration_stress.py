import pytest

from omegaplus_engine.learning.calibration_stress import (
    _wilson_interval,
    run_calibration_stress_grid,
)


def test_wilson_interval_handles_boundaries_and_is_ordered():
    assert _wilson_interval(0, 100)[0] == 0.0
    assert _wilson_interval(100, 100)[1] == 1.0
    low, high = _wilson_interval(5, 100)
    assert 0 < low < high < 1


def test_stress_grid_is_deterministic_and_reports_mc_uncertainty():
    scenarios = [
        {"name": "null-small-clusters", "cluster_count": 12, "true_improvement": 0.0},
        {"name": "positive-effect", "cluster_count": 18, "true_improvement": 0.03},
        {"name": "asymmetric-shock", "cluster_count": 16, "cluster_shock_distribution": "centered_exponential"},
        {"name": "heavy-tail-shock", "cluster_count": 16, "cluster_shock_distribution": "student_t", "student_t_degrees_freedom": 3.5},
    ]
    kwargs = dict(
        repetitions=20,
        bootstrap_iterations=100,
        permutation_iterations=100,
        seed=41,
    )
    first = run_calibration_stress_grid(scenarios, **kwargs)
    second = run_calibration_stress_grid(scenarios, **kwargs)
    assert first == second
    assert first["scenario_count"] == 4
    for row in first["results"]:
        assert 0 <= row["sign_flip_rejection_rate_mc_95_interval"][0]
        assert row["sign_flip_rejection_rate_mc_95_interval"][1] <= 1
        assert row["sign_flip_rejection_rate_mcse"] >= 0
        assert len(row["underlying_report_fingerprint"]) == 64
        assert 0 <= row["empirical_joint_rejection_rate"] <= 1
        assert 0 <= row["joint_rejection_rate_mc_95_interval"][0]
        assert row["joint_rejection_rate_mc_95_interval"][1] <= 1
        assert row["model_performance_evidence"] is False


@pytest.mark.parametrize("scenarios", [
    [],
    "not-a-scenario-list",
    [{"cluster_count": 10}],
    [{"name": "same"}, {"name": "same"}],
    [{"name": "bad", "unknown_parameter": 1}],
    [None],
])
def test_stress_grid_rejects_invalid_scenarios(scenarios):
    with pytest.raises(ValueError):
        run_calibration_stress_grid(
            scenarios,
            repetitions=2,
            bootstrap_iterations=100,
            permutation_iterations=100,
        )


def test_stress_grid_rejects_invalid_global_parameters():
    with pytest.raises(ValueError):
        run_calibration_stress_grid([{"name": "null"}], repetitions=0)
    with pytest.raises(ValueError):
        run_calibration_stress_grid([{"name": "null"}], seed=True)
