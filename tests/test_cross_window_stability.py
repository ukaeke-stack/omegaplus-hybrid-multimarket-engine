import math

import pytest

from omegaplus_engine.learning.cross_window_stability import (
    cross_window_stability_profile,
)


def test_reports_chronological_window_consistency_and_spread():
    result = cross_window_stability_profile({
        "early": [-0.2, -0.1],
        "middle": [-0.1, 0.0],
        "late": [0.1, 0.2],
    })
    assert [item["window"] for item in result["windows"]] == ["early", "middle", "late"]
    assert result["window_count"] == 3
    assert result["total_observation_count"] == 6
    assert result["candidate_better_window_count"] == 2
    assert result["candidate_better_window_fraction"] == pytest.approx(2 / 3)
    assert result["window_mean_range"] == pytest.approx(0.3)
    assert result["direction_consistent"] is False
    assert result["status"] == "descriptive_only"


def test_consistent_candidate_improvement_is_descriptive_not_approval():
    result = cross_window_stability_profile({
        "w1": [-0.3, -0.1],
        "w2": [-0.2, -0.2],
    })
    assert result["direction_consistent"] is True
    assert result["candidate_better_window_fraction"] == 1.0
    assert result["mean_window_loss_delta"] < 0
    assert result["status"] == "descriptive_only"


@pytest.mark.parametrize("windows", [{}, {"only": [0.1]}, {"a": [], "b": [0.1]}])
def test_rejects_missing_or_insufficient_windows(windows):
    with pytest.raises(ValueError):
        cross_window_stability_profile(windows)


@pytest.mark.parametrize("bad", [True, float("nan"), float("inf"), "0.1"])
def test_rejects_invalid_delta_values(bad):
    with pytest.raises(ValueError):
        cross_window_stability_profile({"a": [0.1, bad], "b": [0.2]})


def test_rejects_invalid_window_names_and_sequences():
    with pytest.raises(ValueError, match="window names"):
        cross_window_stability_profile({" ": [0.1], "b": [0.2]})
    with pytest.raises(ValueError, match="numeric sequence"):
        cross_window_stability_profile({"a": "bad", "b": [0.2]})
