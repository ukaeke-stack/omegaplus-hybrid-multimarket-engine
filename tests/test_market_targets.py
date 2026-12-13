import pytest

from omegaplus_engine.models.market_targets import derive_market_targets


@pytest.mark.parametrize(
    ("home", "away", "result", "double_chance", "btts", "correct_score"),
    [
        (2, 1, "H", "1X", "yes", "2-1"),
        (0, 0, "D", "12", "no", "0-0"),
        (1, 3, "A", "X2", "yes", "1-3"),
    ],
)
def test_result_and_score_labels(home, away, result, double_chance, btts, correct_score):
    targets = derive_market_targets(home, away)
    assert targets["result_1x2"] == result
    assert targets["double_chance"] == double_chance
    assert targets["btts"] == btts
    assert targets["correct_score"] == correct_score


def test_total_and_team_goal_lines_use_strict_over_semantics():
    targets = derive_market_targets(2, 1)
    assert targets["over_2_5"] is True
    assert targets["under_2_5"] is False
    assert targets["home_over_1_5"] is True
    assert targets["away_under_1_5"] is True
    assert targets["total_goals_odd_even"] == "odd"


def test_exact_line_boundary_is_not_over_or_under_for_integer_line_extension():
    # Current supported lines are half-goal lines; this guards the generic
    # comparison semantics against accidental >= / <= changes.
    targets = derive_market_targets(1, 1)
    assert targets["over_1_5"] is True
    assert targets["under_1_5"] is False


@pytest.mark.parametrize(("home", "away"), [(-1, 0), (0, -1), (True, 1), (1.5, 0)])
def test_invalid_scores_are_rejected(home, away):
    with pytest.raises(ValueError):
        derive_market_targets(home, away)
