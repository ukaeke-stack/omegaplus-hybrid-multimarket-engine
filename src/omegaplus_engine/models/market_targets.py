"""Deterministic full-time outcome labels for supported football markets.

These are supervised-learning targets derived only from verified final scores.
They are not probabilities, forecasts, odds, or evidence of model performance.
"""
from __future__ import annotations

from typing import TypeAlias

MarketTarget: TypeAlias = str | bool

TOTAL_LINES = (0.5, 1.5, 2.5, 3.5, 4.5)
TEAM_TOTAL_LINES = (0.5, 1.5, 2.5)


def _validate_score(home_goals: int, away_goals: int) -> None:
    for name, value in (("home_goals", home_goals), ("away_goals", away_goals)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")


def derive_market_targets(home_goals: int, away_goals: int) -> dict[str, MarketTarget]:
    """Return stable full-time labels for result, goals and score markets.

    Over/under labels use strict 'over' semantics: total > line. The supported
    half-goal lines therefore have no push outcome. Team totals follow the same
    rule. Half-time, corners, cards and player markets are intentionally absent
    because they cannot be derived from a full-time score alone.
    """
    _validate_score(home_goals, away_goals)
    total = home_goals + away_goals
    if home_goals > away_goals:
        result, double_chance = "H", "1X"
    elif home_goals < away_goals:
        result, double_chance = "A", "X2"
    else:
        result, double_chance = "D", "12"

    targets: dict[str, MarketTarget] = {
        "result_1x2": result,
        "double_chance": double_chance,
        "btts": "yes" if home_goals > 0 and away_goals > 0 else "no",
        "correct_score": f"{home_goals}-{away_goals}",
        "total_goals_odd_even": "odd" if total % 2 else "even",
    }
    for line in TOTAL_LINES:
        key = str(line).replace(".", "_")
        targets[f"over_{key}"] = total > line
        targets[f"under_{key}"] = total < line
    for side, goals in (("home", home_goals), ("away", away_goals)):
        for line in TEAM_TOTAL_LINES:
            key = str(line).replace(".", "_")
            targets[f"{side}_over_{key}"] = goals > line
            targets[f"{side}_under_{key}"] = goals < line
    return targets
