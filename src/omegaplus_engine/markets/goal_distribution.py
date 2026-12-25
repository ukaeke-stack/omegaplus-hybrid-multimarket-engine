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
    """Accept only half-goal lines; whole/quarter lines need push/Asian settlement."""
    try:
        raw_lines = tuple(lines)
    except TypeError as exc:
        raise ValueError("goal lines must be a non-empty iterable of half-goal numbers") from exc
    if not raw_lines:
        raise ValueError("goal lines must be a non-empty iterable of half-goal numbers")
    result = []
    for value in raw_lines:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("goal lines must contain numeric half-goal values")
        line = float(value)
        if not math.isfinite(line) or line < 0 or not math.isclose(line % 1, 0.5, abs_tol=1e-12):
            raise ValueError("goal lines must be finite non-negative half-goal values (0.5, 1.5, ...)")
        result.append(line)
    normalized = tuple(result)
    if len(set(normalized)) != len(normalized):
        raise ValueError("goal lines must be unique")
    return normalized


def goal_market_probabilities(
    home_expected_goals: float,
    away_expected_goals: float,
    *,
    total_goal_lines: Iterable[float] = (0.5, 1.5, 2.5, 3.5, 4.5),
    team_goal_lines: Iterable[float] = (0.5, 1.5, 2.5),
    tail_tolerance: float = 1e-12,
    dixon_coles_rho: float = 0.0,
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

    if isinstance(dixon_coles_rho, bool) or not isinstance(dixon_coles_rho, (int, float)):
        raise ValueError("dixon_coles_rho must be numeric")
    rho = float(dixon_coles_rho)
    if not math.isfinite(rho):
        raise ValueError("dixon_coles_rho must be finite")
    factors = (1 - home_rate * away_rate * rho, 1 + home_rate * rho,
               1 + away_rate * rho, 1 - rho)
    if any(value < 0 for value in factors):
        raise ValueError("dixon_coles_rho makes a low-score correction factor negative")

    home_pmf, home_tail = _poisson_distribution(home_rate, tolerance / 2)
    away_pmf, away_tail = _poisson_distribution(away_rate, tolerance / 2)
    total_rate = home_rate + away_rate
    _, total_tail = _poisson_distribution(total_rate, tolerance)

    # All markets share this adjusted joint score distribution.
    scorelines = []
    for h, p_home in enumerate(home_pmf):
        for a, p_away in enumerate(away_pmf):
            factor = 1.0
            if (h, a) == (0, 0):
                factor = factors[0]
            elif (h, a) == (0, 1):
                factor = factors[1]
            elif (h, a) == (1, 0):
                factor = factors[2]
            elif (h, a) == (1, 1):
                factor = factors[3]
            scorelines.append((h, a, p_home * p_away * factor))

    home_win = sum(p for h, a, p in scorelines if h > a)
    draw = sum(p for h, a, p in scorelines if h == a)
    away_win = sum(p for h, a, p in scorelines if h < a)

    dnb_decisive = home_win + away_win
    dnb = (
        {"home": home_win / dnb_decisive, "away": away_win / dnb_decisive}
        if dnb_decisive > 0 else {"home": None, "away": None}
    )
    total_probabilities = {}
    for line in totals:
        over = sum(p for h, a, p in scorelines if h + a > line)
        total_probabilities[str(line)] = {"over": over, "under": 1.0 - over}

    def team_line_probabilities(team: str, lines: tuple[float, ...]) -> dict:
        return {
            str(line): {
                "over": sum(p for h, a, p in scorelines if (h if team == "home" else a) > line),
                "under": 1.0 - sum(p for h, a, p in scorelines if (h if team == "home" else a) > line),
            }
            for line in lines
        }

    btts_yes = sum(p for h, a, p in scorelines if h > 0 and a > 0)
    scorelines.sort(key=lambda item: item[2], reverse=True)
    return {
        "method": "dixon_coles" if rho != 0.0 else "independent_poisson_baseline",
        "dixon_coles_rho": rho,
        "expected_goals": {"home": home_rate, "away": away_rate, "total": total_rate},
        "markets": {
            "match_result_1x2": {"home": home_win, "draw": draw, "away": away_win},
            "draw_no_bet": dnb,
            "both_teams_to_score": {"yes": btts_yes, "no": 1.0 - btts_yes},
            "total_goals": total_probabilities,
            "home_team_goals": team_line_probabilities("home", team_lines),
            "away_team_goals": team_line_probabilities("away", team_lines),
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
            "assumption": "Dixon-Coles low-score adjustment over independent Poisson marginals" if rho != 0.0 else "home and away goals are independent Poisson variables",
        },
    }
