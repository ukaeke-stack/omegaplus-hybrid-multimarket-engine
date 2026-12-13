"""Deterministic full-time outcome labels for supported football markets.

Targets are derived only from verified final scores. They are not predictions.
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
    """Derive full-time targets; double-chance markets are independent booleans.

    Only half-goal totals are supported, so over/under outcomes cannot push.
    Half-time, corners, cards and player markets require separate source data.
    """
    _validate_score(home_goals, away_goals)
    total = home_goals + away_goals
    targets: dict[str, MarketTarget] = {
        "result_1x2": (
            "H" if home_goals > away_goals else
            "A" if home_goals < away_goals else "D"
        ),
        "double_chance_1x": home_goals >= away_goals,
        "double_chance_12": home_goals != away_goals,
        "double_chance_x2": home_goals <= away_goals,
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
