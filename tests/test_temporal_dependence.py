import pytest

from omegaplus_engine.learning.temporal_dependence import temporal_dependence_profile


def test_independent_alternating_series_has_finite_profile():
    result = temporal_dependence_profile([1.0, -1.0] * 20, max_lag=5)
    assert result["observation_count"] == 40
    assert result["max_lag"] == 5
    assert result["status"] == "estimated"
    assert 1.0 <= result["effective_sample_size"] <= 40.0


def test_constant_series_does_not_claim_an_effective_sample_size():
    result = temporal_dependence_profile([0.25] * 8)
    assert result["status"] == "constant_series_no_variation"
    assert result["effective_sample_size"] is None
    assert result["autocorrelations"] == [None] * 7


def test_max_lag_is_capped_at_n_minus_one():
    result = temporal_dependence_profile([0.1, 0.4, -0.2, 0.3], max_lag=50)
    assert result["max_lag"] == 3
    assert len(result["autocorrelations"]) == 3


@pytest.mark.parametrize("values", [[1.0, 2.0, 3.0], [], "not-a-sequence"])
def test_rejects_insufficient_or_invalid_sequence(values):
    with pytest.raises(ValueError):
        temporal_dependence_profile(values)


@pytest.mark.parametrize("value", [True, float("nan"), float("inf"), "0.2"])
def test_rejects_invalid_loss_delta(value):
    with pytest.raises(ValueError, match="finite numeric"):
        temporal_dependence_profile([0.1, 0.2, value, 0.4])


@pytest.mark.parametrize("max_lag", [True, 0, -1, 1.5])
def test_rejects_invalid_max_lag(max_lag):
    with pytest.raises(ValueError, match="max_lag"):
        temporal_dependence_profile([0.1, 0.2, 0.3, 0.4], max_lag=max_lag)
