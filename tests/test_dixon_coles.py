import math

import pytest

from omegaplus_engine.models.dixon_coles import dixon_coles_score_model
from omegaplus_engine.models.poisson import poisson_goal_model


def test_zero_rho_reproduces_independent_poisson_market_probabilities():
    dc = dixon_coles_score_model(1.45, 1.20, rho=0.0)
    independent = poisson_goal_model(1.45, 1.20)["probabilities"]
    for key in ("home_win", "draw", "away_win", "over_2_5", "under_2_5",
                "both_teams_to_score"):
        assert dc["probabilities"][key] == pytest.approx(independent[key], abs=1e-7)


def test_negative_rho_increases_zero_zero_and_one_one_and_reduces_mixed_low_scores():
    dc = dixon_coles_score_model(1.4, 1.1, rho=-0.08)
    scores = dc["correct_score"]
    independent_00 = math.exp(-1.4) * math.exp(-1.1)
    assert scores["0-0"] > independent_00
    assert scores["1-1"] > math.exp(-1.4) * 1.4 * math.exp(-1.1) * 1.1
    assert scores["0-1"] < math.exp(-1.4) * math.exp(-1.1) * 1.1


def test_all_market_probabilities_and_correct_score_buckets_are_coherent():
    result = dixon_coles_score_model(1.6, 1.0, rho=-0.06)
    probs = result["probabilities"]
    assert probs["home_win"] + probs["draw"] + probs["away_win"] == pytest.approx(1.0)
    assert probs["over_2_5"] + probs["under_2_5"] == pytest.approx(1.0)
    assert probs["home_or_draw"] == pytest.approx(probs["home_win"] + probs["draw"])
    assert sum(result["correct_score"].values()) == pytest.approx(1.0)
    assert len(result["score_matrix"]) > 5


@pytest.mark.parametrize("rho", [float("nan"), float("inf"), True, -1.0, 1.0])
def test_invalid_rho_is_rejected(rho):
    with pytest.raises(ValueError):
        dixon_coles_score_model(1.5, 1.1, rho=rho)


def test_invalid_rates_and_score_grid_limit_are_rejected():
    with pytest.raises(ValueError):
        dixon_coles_score_model(0.0, 1.0, rho=0.0)
    with pytest.raises(ValueError):
        dixon_coles_score_model(1.0, 1.0, rho=0.0, max_reported_goals=11)


def test_rho_must_keep_every_adjustment_factor_positive():
    with pytest.raises(ValueError, match="admissible interval"):
        dixon_coles_score_model(2.0, 1.0, rho=0.6)
