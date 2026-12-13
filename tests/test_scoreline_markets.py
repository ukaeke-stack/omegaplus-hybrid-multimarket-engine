import pytest

from omegaplus_engine.validation.scoreline_markets import scoreline_market_probabilities


def test_scoreline_markets_are_derived_from_one_coherent_distribution():
    result = scoreline_market_probabilities([
        [0.10, 0.10, 0.05],
        [0.10, 0.20, 0.10],
        [0.05, 0.10, 0.20],
    ], correct_score_max_goals=1)
    p = result["probabilities"]
    assert p["home_win"] == pytest.approx(0.25)
    assert p["draw"] == pytest.approx(0.50)
    assert p["away_win"] == pytest.approx(0.25)
    assert p["double_chance_home_or_draw"] == pytest.approx(0.75)
    assert p["double_chance_draw_or_away"] == pytest.approx(0.75)
    assert p["double_chance_home_or_away"] == pytest.approx(0.50)
    assert p["draw_no_bet_home"] == pytest.approx(0.5)
    assert p["both_teams_to_score_yes"] == pytest.approx(0.60)
    assert p["total_over_2_5"] == pytest.approx(0.40)
    assert p["total_under_2_5"] == pytest.approx(0.60)
    assert p["home_team_over_0_5"] == pytest.approx(0.75)
    assert sum(result["correct_score"].values()) == pytest.approx(1.0)
    assert result["correct_score"]["other"] > 0


def test_scoreline_market_probability_mass_and_shape_are_validated():
    with pytest.raises(ValueError, match="rectangular"):
        scoreline_market_probabilities([[0.5, 0.5], [1.0]])
    with pytest.raises(ValueError, match="sum to 1"):
        scoreline_market_probabilities([[0.2, 0.2]])
    with pytest.raises(ValueError, match="finite probability"):
        scoreline_market_probabilities([[float("nan")]])
    with pytest.raises(ValueError, match="duplicates"):
        scoreline_market_probabilities([[1.0]], totals_lines=(0.5, 0.5))


def test_integer_goal_totals_are_not_misclassified_as_over_or_under_half_lines():
    result = scoreline_market_probabilities(
        [[0.2, 0.3], [0.1, 0.4]],
        totals_lines=(0.5, 1.5),
    )
    p = result["probabilities"]
    assert p["total_over_0_5"] + p["total_under_0_5"] == pytest.approx(1.0)
    assert p["total_over_1_5"] + p["total_under_1_5"] == pytest.approx(1.0)


def test_whole_goal_lines_report_push_probability_separately():
    result = scoreline_market_probabilities(
        [[0.1, 0.2, 0.1], [0.1, 0.2, 0.1], [0.1, 0.05, 0.05]],
        totals_lines=(2.0,),
        team_goal_lines=(1.0,),
    )
    p = result["probabilities"]
    assert p["total_over_2_0"] == pytest.approx(0.05)
    assert p["total_under_2_0"] == pytest.approx(0.65)
    assert p["total_push_2_0"] == pytest.approx(0.30)
    assert p["total_over_2_0"] + p["total_under_2_0"] + p["total_push_2_0"] == pytest.approx(1.0)
    assert p["home_team_push_1_0"] == pytest.approx(0.40)
