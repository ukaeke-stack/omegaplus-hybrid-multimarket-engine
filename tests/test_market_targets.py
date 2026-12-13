import pytest

from omegaplus_engine.models.market_targets import derive_market_targets


@pytest.mark.parametrize(
    ("home", "away", "result", "dc1x", "dc12", "dcx2", "btts", "score"),
    [
        (2, 1, "H", True, True, False, "yes", "2-1"),
        (0, 0, "D", True, False, True, "no", "0-0"),
        (1, 3, "A", False, True, True, "yes", "1-3"),
    ],
)
def test_result_double_chance_and_score_labels(
    home, away, result, dc1x, dc12, dcx2, btts, score
):
    targets = derive_market_targets(home, away)
    assert targets["result_1x2"] == result
    assert targets["double_chance_1x"] is dc1x
    assert targets["double_chance_12"] is dc12
    assert targets["double_chance_x2"] is dcx2
    assert targets["btts"] == btts
    assert targets["correct_score"] == score


def test_total_and_team_goal_lines():
    targets = derive_market_targets(2, 1)
    assert targets["over_2_5"] is True
    assert targets["under_2_5"] is False
    assert targets["home_over_1_5"] is True
    assert targets["away_under_1_5"] is True
    assert targets["total_goals_odd_even"] == "odd"


def test_half_goal_lines_have_no_push_state():
    targets = derive_market_targets(1, 1)
    assert targets["over_1_5"] is True
    assert targets["under_1_5"] is False


@pytest.mark.parametrize(("home", "away"), [(-1, 0), (0, -1), (True, 1), (1.5, 0)])
def test_invalid_scores_are_rejected(home, away):
    with pytest.raises(ValueError):
        derive_market_targets(home, away)
