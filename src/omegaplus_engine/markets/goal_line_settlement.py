"""Explicit win/push/loss settlement for whole, half and Asian quarter goal lines.

This module settles a single observed integer goal count. Quarter lines split
the stake equally across the adjacent whole/half lines; no odds or model
probabilities are inferred here.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True, slots=True)
class GoalLineSettlement:
    """Fractions of the original stake assigned to win, push and loss."""

    win_fraction: float
    push_fraction: float
    loss_fraction: float

    def __post_init__(self) -> None:
        values = (self.win_fraction, self.push_fraction, self.loss_fraction)
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in values):
            raise ValueError("settlement fractions must be numeric")
        if any(not math.isfinite(value) or value < 0 or value > 1 for value in values):
            raise ValueError("settlement fractions must be finite values in [0, 1]")
        if not math.isclose(sum(values), 1.0, rel_tol=0.0, abs_tol=1e-12):
            raise ValueError("win, push and loss fractions must sum to 1")

    def net_return_per_unit(self, decimal_odds: Decimal | int | float | str) -> Decimal:
        """Return net profit/loss per original unit staked, after split settlement.

        Winning stake earns odds minus one, pushed stake is returned, and
        losing stake loses its full fraction. The returned value excludes
        returned stake and uses Decimal arithmetic for payout calculations.
        """
        if isinstance(decimal_odds, bool):
            raise ValueError("decimal_odds must be finite and greater than 1")
        try:
            odds = Decimal(str(decimal_odds))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValueError("decimal_odds must be finite and greater than 1") from exc
        if not odds.is_finite() or odds <= Decimal("1"):
            raise ValueError("decimal_odds must be finite and greater than 1")
        win = Decimal(str(self.win_fraction))
        loss = Decimal(str(self.loss_fraction))
        return win * (odds - Decimal("1")) - loss


def _single_line_outcome(goals: int, line: float, selection: str) -> str:
    if goals > line:
        over_wins = True
    elif goals < line:
        over_wins = False
    else:
        return "push"
    wins = over_wins if selection == "over" else not over_wins
    return "win" if wins else "loss"


def settle_goal_line(goals: int, line: float, selection: str) -> GoalLineSettlement:
    """Settle over/under for a non-negative whole, half or quarter goal line.

    Quarter lines (for example 2.25 and 2.75) split stake 50/50 across the
    adjacent whole/half lines. A whole-line equality is a push. Half lines
    cannot push. The returned fractions describe stake treatment, not returns.
    """
    if isinstance(goals, bool) or not isinstance(goals, int) or goals < 0:
        raise ValueError("goals must be a non-negative integer")
    if selection not in {"over", "under"}:
        raise ValueError("selection must be 'over' or 'under'")
    if isinstance(line, bool) or not isinstance(line, (int, float)):
        raise ValueError("line must be numeric")
    value = float(line)
    if not math.isfinite(value) or value < 0:
        raise ValueError("line must be finite and non-negative")
    quarter_units = round(value * 4)
    if not math.isclose(value * 4, quarter_units, rel_tol=0.0, abs_tol=1e-10):
        raise ValueError("line must use whole, half or quarter-goal increments")

    fraction = quarter_units % 2
    if fraction == 1:  # .25 or .75: split into the adjacent .0/.5 contracts
        lower = math.floor(value * 2) / 2
        upper = lower + 0.5
        outcomes = (
            _single_line_outcome(goals, lower, selection),
            _single_line_outcome(goals, upper, selection),
        )
        return GoalLineSettlement(
            win_fraction=outcomes.count("win") / 2,
            push_fraction=outcomes.count("push") / 2,
            loss_fraction=outcomes.count("loss") / 2,
        )

    outcome = _single_line_outcome(goals, value, selection)
    return GoalLineSettlement(
        win_fraction=1.0 if outcome == "win" else 0.0,
        push_fraction=1.0 if outcome == "push" else 0.0,
        loss_fraction=1.0 if outcome == "loss" else 0.0,
    )
