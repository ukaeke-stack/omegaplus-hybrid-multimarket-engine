"""Full-time multi-market probabilities from independent Poisson goal rates.

This is a transparent statistical baseline, not a trained or validated
predictive model. It converts expected-goal rates into market probabilities.
"""
from __future__ import annotations

import math

from omegaplus_engine.models.poisson import poisson_pmf


TOTAL_LINES = (0.5, 1.5, 2.5, 3.5, 4.5)
TEAM_TOTAL_LINES = (0.5, 1.5, 2.5)


def _distribution(rate: float) -> list[float]:
    if isinstance(rate, bool):
        raise ValueError("expected-goals rates must be finite positive numbers")
    try:
        value = float(rate)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("expected-goals rates must be finite positive numbers") from exc
    if not math.isfinite(value) or value <= 0 or value > 100:
        raise ValueError("expected-goals rates must be finite and in (0, 100]")
    limit = min(250, max(20, math.ceil(value + 12 * math.sqrt(value) + 20)))
    probabilities = [poisson_pmf(value, goals) for goals in range(limit + 1)]
    mass = sum(probabilities)
    if not math.isfinite(mass) or mass <= 0:
        raise ArithmeticError("failed to construct a valid Poisson goal distribution")
    # Normalize the negligible omitted tail so downstream market probabilities
    # form a coherent probability distribution.
    return [p / mass for p in probabilities]


def poisson_multimarket_probabilities(
    home_expected_goals: float, away_expected_goals: float
) -> dict:
    """Calculate coherent full-time market probabilities from two goal rates.

    Returns 1X2, all three double-chance markets, BTTS, total/team goal
    over-under lines, odd/even and the ten most likely exact scorelines.
    """
    home = _distribution(home_expected_goals)
    away = _distribution(away_expected_goals)
    home_win = draw = away_win = 0.0
    btts = 0.0
    scorelines: list[tuple[str, float]] = []
    total_goal_mass: dict[int, float] = {}
    home_marginal = home
    away_marginal = away

    for h, ph in enumerate(home):
        for a, pa in enumerate(away):
            probability = ph * pa
            if h > a:
                home_win += probability
            elif h == a:
                draw += probability
            else:
                away_win += probability
            if h > 0 and a > 0:
                btts += probability
            total_goal_mass[h + a] = total_goal_mass.get(h + a, 0.0) + probability
            scorelines.append((f"{h}-{a}", probability))

    markets: dict[str, float] = {
        "home_win": home_win,
        "draw": draw,
        "away_win": away_win,
        "double_chance_1x": home_win + draw,
        "double_chance_12": home_win + away_win,
        "double_chance_x2": draw + away_win,
        "btts_yes": btts,
        "btts_no": 1.0 - btts,
    }
    for line in TOTAL_LINES:
        key = str(line).replace(".", "_")
        under = sum(p for goals, p in total_goal_mass.items() if goals < line)
        markets[f"under_{key}"] = under
        markets[f"over_{key}"] = 1.0 - under
    for side, distribution in (("home", home_marginal), ("away", away_marginal)):
        for line in TEAM_TOTAL_LINES:
            key = str(line).replace(".", "_")
            under = sum(distribution[: math.ceil(line)])
            markets[f"{side}_under_{key}"] = under
            markets[f"{side}_over_{key}"] = 1.0 - under

    odd = sum(p for goals, p in total_goal_mass.items() if goals % 2)
    markets["total_goals_odd"] = odd
    markets["total_goals_even"] = 1.0 - odd

    return {
        "expected_goals": {
            "home": float(home_expected_goals),
            "away": float(away_expected_goals),
            "total": float(home_expected_goals) + float(away_expected_goals),
        },
        "probabilities": {key: round(value, 10) for key, value in markets.items()},
        "top_correct_scores": [
            {"score": score, "probability": round(probability, 10)}
            for score, probability in sorted(scorelines, key=lambda item: item[1], reverse=True)[:10]
        ],
        "method": "independent_poisson_full_time_market_distribution",
        "training_status": "statistical_baseline_not_trained",
    }
