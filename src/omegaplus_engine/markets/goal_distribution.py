"""Coherent market probabilities derived from one independent-Poisson score model.

This is a transparent statistical baseline, not a trained or calibrated model.
It deliberately does not emit live Prediction records or enable planned markets.
"""
from __future__ import annotations

import math
from typing import Iterable


def _validate_rate(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be numeric")
    rate = float(value)
    if not math.isfinite(rate) or rate < 0 or rate > 50:
        raise ValueError(f"{name} must be finite and between 0 and 50")
    return rate


def _poisson_distribution(rate: float, tolerance: float) -> tuple[list[float], float]:
    """Return probabilities from zero upward and the omitted upper-tail mass."""
    if rate == 0:
        return [1.0], 0.0
    probability = math.exp(-rate)
    probabilities = [probability]
    cumulative = probability
    goals = 0
    while 1.0 - cumulative > tolerance:
        goals += 1
        probability *= rate / goals
        probabilities.append(probability)
        cumulative += probability
        if goals >= 1000:
            raise ArithmeticError("Poisson tail did not converge within 1,000 goals")
    return probabilities, max(0.0, 1.0 - cumulative)


def _validate_lines(lines: Iterable[float]) -> tuple[float, ...]:
    result = tuple(float(line) for line in lines)
    if not result or any(not math.isfinite(line) or line < 0 for line in result):
        raise ValueError("goal lines must be a non-empty sequence of finite non-negative values")
    if len(set(result)) != len(result):
        raise ValueError("goal lines must be unique")
    return result


def goal_market_probabilities(
    home_expected_goals: float,
    away_expected_goals: float,
    *,
    total_goal_lines: Iterable[float] = (0.5, 1.5, 2.5, 3.5, 4.5),
    team_goal_lines: Iterable[float] = (0.5, 1.5, 2.5),
    tail_tolerance: float = 1e-12,
) -> dict:
    """Derive internally coherent FT score, totals, 1X2, DNB and BTTS probabilities.

    Goal rates are inputs from an upstream model. This function does not estimate
    those rates from data. The independent-Poisson assumption is a baseline and
    may understate dependence, low-score correlation and changing match state.
    """
    home_rate = _validate_rate(home_expected_goals, "home_expected_goals")
    away_rate = _validate_rate(away_expected_goals, "away_expected_goals")
    totals = _validate_lines(total_goal_lines)
    team_lines = _validate_lines(team_goal_lines)
    if isinstance(tail_tolerance, bool) or not isinstance(tail_tolerance, (int, float)):
        raise ValueError("tail_tolerance must be numeric")
    tolerance = float(tail_tolerance)
    if not math.isfinite(tolerance) or not 1e-15 <= tolerance <= 1e-6:
        raise ValueError("tail_tolerance must be between 1e-15 and 1e-6")

    home_pmf, home_tail = _poisson_distribution(home_rate, tolerance / 2)
    away_pmf, away_tail = _poisson_distribution(away_rate, tolerance / 2)
    total_rate = home_rate + away_rate
    total_pmf, total_tail = _poisson_distribution(total_rate, tolerance)

    home_win = draw = away_win = 0.0
    scorelines = []
    for home_goals, p_home in enumerate(home_pmf):
        for away_goals, p_away in enumerate(away_pmf):
            probability = p_home * p_away
            if home_goals > away_goals:
                home_win += probability
            elif home_goals == away_goals:
                draw += probability
            else:
                away_win += probability
            scorelines.append((home_goals, away_goals, probability))

    dnb_decisive = home_win + away_win
    dnb = (
        {"home": home_win / dnb_decisive, "away": away_win / dnb_decisive}
        if dnb_decisive > 0 else {"home": None, "away": None}
    )
    total_probabilities = {}
    for line in totals:
        over = sum(probability for goals, probability in enumerate(total_pmf) if goals > line)
        total_probabilities[str(line)] = {"over": over, "under": 1.0 - over}

    def team_line_probabilities(pmf: list[float], lines: tuple[float, ...]) -> dict:
        return {
            str(line): {
                "over": sum(p for goals, p in enumerate(pmf) if goals > line),
                "under": 1.0 - sum(p for goals, p in enumerate(pmf) if goals > line),
            }
            for line in lines
        }

    btts_yes = (1.0 - math.exp(-home_rate)) * (1.0 - math.exp(-away_rate))
    scorelines.sort(key=lambda item: item[2], reverse=True)
    return {
        "method": "independent_poisson_baseline",
        "expected_goals": {"home": home_rate, "away": away_rate, "total": total_rate},
        "markets": {
            "match_result_1x2": {"home": home_win, "draw": draw, "away": away_win},
            "draw_no_bet": dnb,
            "both_teams_to_score": {"yes": btts_yes, "no": 1.0 - btts_yes},
            "total_goals": total_probabilities,
            "home_team_goals": team_line_probabilities(home_pmf, team_lines),
            "away_team_goals": team_line_probabilities(away_pmf, team_lines),
            "correct_score_top_10": [
                {"home": h, "away": a, "probability": p}
                for h, a, p in scorelines[:10]
            ],
        },
        "diagnostics": {
            "home_tail_mass": home_tail,
            "away_tail_mass": away_tail,
            "total_goals_tail_mass": total_tail,
            "score_grid_covered_mass": sum(item[2] for item in scorelines),
            "assumption": "home and away goals are independent Poisson variables",
        },
    }
