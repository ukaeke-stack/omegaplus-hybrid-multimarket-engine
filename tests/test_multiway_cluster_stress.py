import pytest

from omegaplus_engine.learning.multiway_cluster_stress import (
    _wilson_interval,
    run_multiway_coverage_stress,
)


def test_wilson_interval_is_bounded_and_ordered():
    low, high = _wilson_interval(8, 10)
    assert 0 <= low < high <= 1
    assert _wilson_interval(0, 10)[0] == 0.0
    assert _wilson_interval(10, 10)[1] == 1.0


def test_crossed_cluster_stress_is_reproducible_and_reports_uncertainty():
    kwargs = {
        "repetitions": 3,
        "clusters_per_dimension": 30,
        "seed": 77,
    }
    first = run_multiway_coverage_stress(**kwargs)
    second = run_multiway_coverage_stress(**kwargs)
    assert first == second
    assert first["dgp"] == "balanced_two_way_additive_random_effects"
    assert first["observations_per_repetition"] == 900
    assert 0 <= first["interval_coverage"] <= 1
    assert first["coverage_mcse"] >= 0
    assert len(first["coverage_mc_95_wilson_interval"]) == 2
    assert first["synthetic_data_only"] is True
    assert first["model_performance_evidence"] is False


@pytest.mark.parametrize("kwargs", [
    {"repetitions": 0},
    {"clusters_per_dimension": 29},
    {"team_effect_sd": -1},
    {"cell_noise_sd": float("nan")},
    {"confidence_level": 1.0},
    {"seed": True},
])
def test_crossed_cluster_stress_rejects_invalid_parameters(kwargs):
    with pytest.raises(ValueError):
        run_multiway_coverage_stress(**kwargs)
