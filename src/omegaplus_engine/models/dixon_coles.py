"""Dixon-Coles low-score-adjusted full-time scoreline distribution.

A statistical model component, not a trained or validated prediction system.
"""
from __future__ import annotations

import math

from omegaplus_engine.models.poisson import poisson_pmf

TOTAL_LINES = (0.5, 1.5, 2.5, 3.5, 4.5)
TEAM_TOTAL_LINES = (0.5, 1.5, 2.5)


def _rate(value: float, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be finite and in (0, 100]")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be finite and in (0, 100]") from exc
    if not math.isfinite(result) or not 0 < result <= 100:
        raise ValueError(f"{name} must be finite and in (0, 100]")
    return result


def _goal_distribution(rate: float) -> list[float]:
    limit = min(250, max(20, math.ceil(rate + 12 * math.sqrt(rate) + 20)))
    values = [poisson_pmf(rate, goals) for goals in range(limit + 1)]
    mass = sum(values)
    if not math.isfinite(mass) or mass <= 0:
        raise ArithmeticError("could not construct Poisson goal distribution")
    return [value / mass for value in values]


def dixon_coles_probabilities(
    home_expected_goals: float,
    away_expected_goals: float,
    rho: float = 0.0,
) -> dict:
    """Return market probabilities from a Dixon-Coles adjusted score matrix.

    The standard tau correction is applied only to 0-0, 0-1, 1-0 and 1-1.
    The finite score matrix is normalized after correction to account for
    numerical truncation. rho=0 reproduces the independent-Poisson model.
    """
    home_rate = _rate(home_expected_goals, "home_expected_goals")
    away_rate = _rate(away_expected_goals, "away_expected_goals")
    if isinstance(rho, bool):
        raise ValueError("rho must be finite")
    try:
        correlation = float(rho)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("rho must be finite") from exc
    if not math.isfinite(correlation):
        raise ValueError("rho must be finite")

    tau = {
        (0, 0): 1.0 - home_rate * away_rate * correlation,
        (0, 1): 1.0 + home_rate * correlation,
        (1, 0): 1.0 + away_rate * correlation,
        (1, 1): 1.0 - correlation,
    }
    if any(value < 0 for value in tau.values()):
        raise ValueError("rho produces a negative low-score adjustment")

    home = _goal_distribution(home_rate)
    away = _goal_distribution(away_rate)
    matrix: list[list[float]] = []
    for h, ph in enumerate(home):
        row = []
        for a, pa in enumerate(away):
            row.append(ph * pa * tau.get((h, a), 1.0))
        matrix.append(row)

    mass = sum(sum(row) for row in matrix)
    if not math.isfinite(mass) or mass <= 0:
        raise ArithmeticError("adjusted score matrix has invalid probability mass")
    matrix = [[value / mass for value in row] for row in matrix]

    home_win = draw = away_win = btts = odd = 0.0
    total_mass: dict[int, float] = {}
    scores: list[tuple[str, float]] = []
    home_marginal = [sum(row) for row in matrix]
    away_marginal = [sum(matrix[h][a] for h in range(len(matrix))) for a in range(len(away))]
    for h, row in enumerate(matrix):
        for a, probability in enumerate(row):
            if h > a:
                home_win += probability
            elif h == a:
                draw += probability
            else:
                away_win += probability
            if h > 0 and a > 0:
                btts += probability
            if (h + a) % 2:
                odd += probability
            total_mass[h + a] = total_mass.get(h + a, 0.0) + probability
            scores.append((f"{h}-{a}", probability))

    markets = {
        "home_win": home_win,
        "draw": draw,
        "away_win": away_win,
        "double_chance_1x": home_win + draw,
        "double_chance_12": home_win + away_win,
        "double_chance_x2": draw + away_win,
        "btts_yes": btts,
        "btts_no": 1.0 - btts,
        "total_goals_odd": odd,
        "total_goals_even": 1.0 - odd,
    }
    for line in TOTAL_LINES:
        key = str(line).replace(".", "_")
        under = sum(p for goals, p in total_mass.items() if goals < line)
        markets[f"under_{key}"] = under
        markets[f"over_{key}"] = 1.0 - under
    for side, marginal in (("home", home_marginal), ("away", away_marginal)):
        for line in TEAM_TOTAL_LINES:
            key = str(line).replace(".", "_")
            under = sum(marginal[: math.ceil(line)])
            markets[f"{side}_under_{key}"] = under
            markets[f"{side}_over_{key}"] = 1.0 - under

    return {
        "expected_goals": {"home": home_rate, "away": away_rate, "total": home_rate + away_rate},
        "rho": correlation,
        "probabilities": {key: round(value, 10) for key, value in markets.items()},
        "top_correct_scores": [
            {"score": score, "probability": round(probability, 10)}
            for score, probability in sorted(scores, key=lambda item: item[1], reverse=True)[:10]
        ],
        "method": "dixon_coles_low_score_adjusted",
        "training_status": "statistical_component_not_trained",
    }


def dixon_coles_scoreline_distribution(
    home_expected_goals: float,
    away_expected_goals: float,
    rho: float = 0.0,
) -> list[dict]:
    """Return the complete normalized finite scoreline distribution.

    Unlike the presentation-oriented top-score output, this includes every
    scoreline in the model's truncated support so ensembles can blend the
    underlying distributions before ranking correct scores.
    """
    home_rate = _rate(home_expected_goals, "home_expected_goals")
    away_rate = _rate(away_expected_goals, "away_expected_goals")
    if isinstance(rho, bool):
        raise ValueError("rho must be finite")
    try:
        correlation = float(rho)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("rho must be finite") from exc
    if not math.isfinite(correlation):
        raise ValueError("rho must be finite")
    tau = {
        (0, 0): 1.0 - home_rate * away_rate * correlation,
        (0, 1): 1.0 + home_rate * correlation,
        (1, 0): 1.0 + away_rate * correlation,
        (1, 1): 1.0 - correlation,
    }
    if any(value < 0 for value in tau.values()):
        raise ValueError("rho produces a negative low-score adjustment")
    home = _goal_distribution(home_rate)
    away = _goal_distribution(away_rate)
    matrix = [
        [ph * pa * tau.get((hg, ag), 1.0) for ag, pa in enumerate(away)]
        for hg, ph in enumerate(home)
    ]
    mass = sum(sum(row) for row in matrix)
    if not math.isfinite(mass) or mass <= 0:
        raise ArithmeticError("adjusted score matrix has invalid probability mass")
    return [
        {"score": f"{hg}-{ag}", "probability": probability / mass}
        for hg, row in enumerate(matrix)
        for ag, probability in enumerate(row)
    ]
