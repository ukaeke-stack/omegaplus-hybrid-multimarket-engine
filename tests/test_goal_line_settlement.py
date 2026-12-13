import pytest
from decimal import Decimal

from omegaplus_engine.markets.goal_line_settlement import settle_goal_line


@pytest.mark.parametrize(
    ("goals", "line", "selection", "expected"),
    [
        (3, 2.5, "over", (1, 0, 0)),
        (2, 2.5, "over", (0, 0, 1)),
        (2, 2.0, "over", (0, 1, 0)),
        (3, 2.0, "under", (0, 0, 1)),
        (1, 2.0, "under", (1, 0, 0)),
        (2, 2.25, "over", (0, 0.5, 0.5)),
        (2, 2.25, "under", (0.5, 0.5, 0)),
        (3, 2.25, "over", (1, 0, 0)),
        (2, 2.75, "over", (0, 0, 1)),
        (3, 2.75, "over", (0.5, 0.5, 0)),
        (3, 2.75, "under", (0, 0.5, 0.5)),
        (2, 2.75, "under", (1, 0, 0)),
        (0, 0.25, "under", (0.5, 0.5, 0)),
    ],
)
def test_whole_half_and_quarter_goal_line_settlement(goals, line, selection, expected):
    result = settle_goal_line(goals, line, selection)
    assert (result.win_fraction, result.push_fraction, result.loss_fraction) == expected


@pytest.mark.parametrize(
    ("goals", "line", "selection"),
    [
        (True, 2.5, "over"),
        (-1, 2.5, "over"),
        (2.5, 2.5, "over"),
        (2, -0.25, "under"),
        (2, 2.1, "over"),
        (2, float("nan"), "over"),
        (2, float("inf"), "under"),
        (2, 2.5, "draw"),
        (2, True, "over"),
        (2, "2.5", "over"),
    ],
)
def test_invalid_goal_line_settlement_inputs_are_rejected(goals, line, selection):
    with pytest.raises(ValueError):
        settle_goal_line(goals, line, selection)


def test_quarter_line_stake_fractions_always_sum_to_one():
    for line in (0.25, 0.75, 1.25, 1.75, 2.25, 2.75, 3.25):
        for goals in range(8):
            for selection in ("over", "under"):
                result = settle_goal_line(goals, line, selection)
                assert result.win_fraction + result.push_fraction + result.loss_fraction == 1


@pytest.mark.parametrize(
    ("goals", "line", "selection", "odds", "expected"),
    [
        (3, 2.5, "over", "2.00", "1.00"),
        (2, 2.5, "over", "2.00", "-1.00"),
        (2, 2.0, "over", "2.00", "0.00"),
        (2, 2.25, "over", "2.00", "-0.50"),
        (2, 2.25, "under", "2.00", "0.50"),
        (3, 2.25, "over", "2.00", "1.00"),
        (3, 2.75, "over", "2.00", "0.50"),
    ],
)
def test_net_return_accounts_for_win_push_and_loss_fractions(
    goals, line, selection, odds, expected
):
    settlement = settle_goal_line(goals, line, selection)
    assert settlement.net_return_per_unit(odds) == Decimal(expected)


@pytest.mark.parametrize("odds", [True, 1, 0, -2, float("nan"), float("inf"), "not-odds"])
def test_net_return_rejects_invalid_decimal_odds(odds):
    settlement = settle_goal_line(3, 2.5, "over")
    with pytest.raises(ValueError):
        settlement.net_return_per_unit(odds)
