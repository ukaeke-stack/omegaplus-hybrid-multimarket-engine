import math

import pytest

from omegaplus_engine.models.poisson import poisson_goal_model, poisson_pmf


def test_poisson_pmf_matches_known_zero_goal_probability():
    assert poisson_pmf(2.0, 0) == pytest.approx(math.exp(-2.0))


def test_over_under_probabilities_are_complements():
    result = poisson_goal_model(1.45, 1.20)
    probs = result["probabilities"]
    assert probs["over_2_5"] + probs["under_2_5"] == pytest.approx(1.0)
    assert 0 < probs["over_2_5"] < 1
    assert probs["both_teams_to_score"] == pytest.approx((1 - math.exp(-1.45)) * (1 - math.exp(-1.20)), abs=1e-8)


def test_result_probabilities_sum_close_to_one():
    probs = poisson_goal_model(1.7, 0.9)["probabilities"]
    assert probs["home_win"] + probs["draw"] + probs["away_win"] == pytest.approx(1.0, abs=1e-6)


@pytest.mark.parametrize("bad", [0, -1, float("nan"), float("inf")])
def test_expected_goals_must_be_finite_and_positive(bad):
    with pytest.raises(ValueError):
        poisson_goal_model(bad, 1.0)
