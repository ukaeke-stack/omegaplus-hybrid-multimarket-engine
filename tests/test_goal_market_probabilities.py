import math

import pytest

from omegaplus_engine.markets.goal_distribution import goal_market_probabilities


def test_markets_are_coherent_and_share_one_score_distribution():
    result = goal_market_probabilities(1.55, 1.10)
    markets = result["markets"]
    one_x_two = markets["match_result_1x2"]
    assert math.isclose(sum(one_x_two.values()), 1.0, abs_tol=1e-10)
    assert math.isclose(
        markets["both_teams_to_score"]["yes"],
        (1 - math.exp(-1.55)) * (1 - math.exp(-1.10)),
        abs_tol=1e-12,
    )
    assert markets["total_goals"]["0.5"]["over"] >= markets["total_goals"]["1.5"]["over"]
    assert markets["total_goals"]["1.5"]["over"] >= markets["total_goals"]["2.5"]["over"]
    assert markets["total_goals"]["2.5"]["over"] >= markets["total_goals"]["3.5"]["over"]
    assert math.isclose(
        markets["draw_no_bet"]["home"] + markets["draw_no_bet"]["away"],
        1.0,
        abs_tol=1e-12,
    )


def test_zero_goal_rate_is_supported_without_nan_or_division_errors():
    result = goal_market_probabilities(0, 1.2)
    markets = result["markets"]
    assert markets["home_team_goals"]["0.5"]["over"] == 0
    assert markets["both_teams_to_score"]["yes"] == 0
    assert markets["match_result_1x2"]["home"] == 0
    assert markets["match_result_1x2"]["draw"] > 0


def test_both_zero_rates_make_draw_no_bet_undefined():
    result = goal_market_probabilities(0, 0)
    assert result["markets"]["draw_no_bet"] == {"home": None, "away": None}


def test_tail_mass_is_bounded_and_score_grid_is_complete_to_tolerance():
    result = goal_market_probabilities(2.4, 1.8)
    diagnostics = result["diagnostics"]
    assert diagnostics["home_tail_mass"] <= 5.1e-13
    assert diagnostics["away_tail_mass"] <= 5.1e-13
    assert diagnostics["total_goals_tail_mass"] <= 1.1e-12
    assert diagnostics["score_grid_covered_mass"] >= 1 - 1.1e-12


@pytest.mark.parametrize("rates", [(-0.1, 1), (1, float("nan")), (51, 1), (True, 1)])
def test_invalid_goal_rates_are_rejected(rates):
    with pytest.raises(ValueError):
        goal_market_probabilities(*rates)


def test_invalid_lines_are_rejected():
    with pytest.raises(ValueError):
        goal_market_probabilities(1.2, 1.1, total_goal_lines=(0.5, 0.5))
    with pytest.raises(ValueError):
        goal_market_probabilities(1.2, 1.1, team_goal_lines=(-0.5,))
