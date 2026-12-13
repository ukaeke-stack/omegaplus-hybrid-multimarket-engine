"""Dixon-Coles low-score-adjusted football score probabilities.

The caller supplies independently estimated home/away expected-goals rates
and a fitted rho parameter. This module does not estimate rho from data.
"""
from __future__ import annotations

import math

from omegaplus_engine.models.poisson import _goal_limit, _validate_rate, poisson_pmf


def _validate_rho(rho: float, home_rate: float, away_rate: float) -> float:
    if isinstance(rho, bool):
        raise ValueError("rho must be a finite number")
    try:
        value = float(rho)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("rho must be a finite number") from exc
    if not math.isfinite(value):
        raise ValueError("rho must be a finite number")
    # Ensure every Dixon-Coles low-score correction factor is strictly positive.
    lower = max(-1.0 / home_rate, -1.0 / away_rate)
    upper = min(1.0, 1.0 / (home_rate * away_rate))
    if not lower < value < upper:
        raise ValueError(f"rho must be in the admissible interval ({lower}, {upper})")
    return value


def dixon_coles_score_model(
    home_expected_goals: float,
    away_expected_goals: float,
    *,
    rho: float,
    max_reported_goals: int = 4,
) -> dict:
    """Return a normalized score matrix and derived full-time market probabilities.

    Dixon-Coles adjusts only 0-0, 0-1, 1-0 and 1-1 probabilities. rho must
    come from a leakage-safe training procedure; it is deliberately required
    rather than silently defaulted or estimated on the prediction fixture.
    """
    home_rate = _validate_rate(home_expected_goals, "home_expected_goals")
    away_rate = _validate_rate(away_expected_goals, "away_expected_goals")
    rho_value = _validate_rho(rho, home_rate, away_rate)
    if (isinstance(max_reported_goals, bool) or not isinstance(max_reported_goals, int)
            or not 0 <= max_reported_goals <= 10):
        raise ValueError("max_reported_goals must be an integer from 0 to 10")

    home_limit, away_limit = _goal_limit(home_rate), _goal_limit(away_rate)
    matrix = []
    for home_goals in range(home_limit + 1):
        row = []
        p_home = poisson_pmf(home_rate, home_goals)
        for away_goals in range(away_limit + 1):
            correction = 1.0
            if home_goals == 0 and away_goals == 0:
                correction = 1.0 - home_rate * away_rate * rho_value
            elif home_goals == 0 and away_goals == 1:
                correction = 1.0 + home_rate * rho_value
            elif home_goals == 1 and away_goals == 0:
                correction = 1.0 + away_rate * rho_value
            elif home_goals == 1 and away_goals == 1:
                correction = 1.0 - rho_value
            row.append(p_home * poisson_pmf(away_rate, away_goals) * correction)
        matrix.append(row)

    # Truncation is negligible at these limits; normalize its residual tail.
    total_mass = sum(sum(row) for row in matrix)
    if not math.isfinite(total_mass) or total_mass <= 0:
        raise ArithmeticError("score matrix has invalid probability mass")
    matrix = [[value / total_mass for value in row] for row in matrix]

    home_win = draw = away_win = 0.0
    totals: dict[int, float] = {}
    home_zero = away_zero = both_score = 0.0
    score_lookup: dict[str, float] = {}
    for h, row in enumerate(matrix):
        for a, probability in enumerate(row):
            if h > a:
                home_win += probability
            elif h == a:
                draw += probability
            else:
                away_win += probability
            totals[h + a] = totals.get(h + a, 0.0) + probability
            if h == 0:
                home_zero += probability
            if a == 0:
                away_zero += probability
            if h > 0 and a > 0:
                both_score += probability
            if h <= max_reported_goals and a <= max_reported_goals:
                score_lookup[f"{h}-{a}"] = probability

    total_probability = lambda line: sum(p for goals, p in totals.items() if goals > line)
    under_probability = lambda line: sum(p for goals, p in totals.items() if goals <= line)
    score_grid_mass = sum(score_lookup.values())
    score_lookup["other"] = max(0.0, 1.0 - score_grid_mass)

    return {
        "expected_goals": {
            "home": round(home_rate, 6), "away": round(away_rate, 6),
            "total": round(home_rate + away_rate, 6),
        },
        "rho": rho_value,
        "probabilities": {
            "home_win": home_win, "draw": draw, "away_win": away_win,
            "home_or_draw": home_win + draw,
            "draw_or_away": draw + away_win,
            "home_or_away": home_win + away_win,
            "draw_no_bet_home": home_win / (home_win + away_win) if home_win + away_win else None,
            "draw_no_bet_away": away_win / (home_win + away_win) if home_win + away_win else None,
            "both_teams_to_score": both_score,
            "home_team_over_0_5": 1.0 - home_zero,
            "away_team_over_0_5": 1.0 - away_zero,
            "over_0_5": total_probability(0), "under_0_5": under_probability(0),
            "over_1_5": total_probability(1), "under_1_5": under_probability(1),
            "over_2_5": total_probability(2), "under_2_5": under_probability(2),
            "over_3_5": total_probability(3), "under_3_5": under_probability(3),
            "over_4_5": total_probability(4), "under_4_5": under_probability(4),
        },
        "correct_score": score_lookup,
        "score_matrix": matrix,
        "method": "dixon_coles_low_score_adjusted",
        "rho_estimation_status": "caller_supplied_not_fitted_by_this_function",
    }
