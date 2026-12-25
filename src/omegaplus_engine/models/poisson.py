"""Independent Poisson goal model; pure calculations only."""

from __future__ import annotations

import math


def _validate_rate(rate: float, name: str) -> float:
    value = float(rate)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a finite positive expected-goals rate")
    return value


def poisson_pmf(rate: float, goals: int) -> float:
    """Probability of exactly goals under a Poisson rate."""
    rate = _validate_rate(rate, "rate")
    if isinstance(goals, bool) or not isinstance(goals, int) or goals < 0:
        raise ValueError("goals must be a non-negative integer")
    return math.exp(-rate + goals * math.log(rate) - math.lgamma(goals + 1))


def _goal_limit(rate: float) -> int:
    return max(12, math.ceil(rate + 10 * math.sqrt(rate) + 10))


def poisson_goal_model(home_expected_goals: float, away_expected_goals: float) -> dict:
    """Return independent-Poisson 1X2 and goal-market probabilities.

    Over 2.5 is calculated from the sum of independent Poisson variables,
    itself Poisson with rate home plus away.
    """
    home_rate = _validate_rate(home_expected_goals, "home_expected_goals")
    away_rate = _validate_rate(away_expected_goals, "away_expected_goals")
    total_rate = home_rate + away_rate
    home_probs = [poisson_pmf(home_rate, g) for g in range(_goal_limit(home_rate) + 1)]
    away_probs = [poisson_pmf(away_rate, g) for g in range(_goal_limit(away_rate) + 1)]

    home_win = draw = away_win = 0.0
    for home_goals, p_home in enumerate(home_probs):
        for away_goals, p_away in enumerate(away_probs):
            probability = p_home * p_away
            if home_goals > away_goals:
                home_win += probability
            elif home_goals == away_goals:
                draw += probability
            else:
                away_win += probability

    under_2_5 = sum(poisson_pmf(total_rate, goals) for goals in range(3))
    over_2_5 = 1.0 - under_2_5
    btts = (1.0 - math.exp(-home_rate)) * (1.0 - math.exp(-away_rate))
    return {
        "expected_goals": {"home": round(home_rate, 4), "away": round(away_rate, 4), "total": round(total_rate, 4)},
        "probabilities": {
            "home_win": round(home_win, 8), "draw": round(draw, 8), "away_win": round(away_win, 8),
            "over_2_5": round(over_2_5, 8), "under_2_5": round(under_2_5, 8),
            "both_teams_to_score": round(btts, 8),
        },
        "method": "independent_poisson",
    }
