"""Derive related markets from one coherent joint score probability matrix."""

from __future__ import annotations

import math
from collections.abc import Mapping


Score = tuple[int, int]


def validate_score_matrix(matrix: Mapping[Score, float]) -> None:
    if not matrix:
        raise ValueError("score matrix must not be empty")
    total = 0.0
    for score, raw_probability in matrix.items():
        if (
            not isinstance(score, tuple) or len(score) != 2
            or any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in score)
        ):
            raise ValueError(f"Invalid score key: {score!r}")
        probability = float(raw_probability)
        if not math.isfinite(probability) or not 0.0 <= probability <= 1.0:
            raise ValueError(f"Invalid probability for score {score!r}")
        total += probability
    if not math.isclose(total, 1.0, rel_tol=0.0, abs_tol=1e-6):
        raise ValueError("score matrix probabilities must sum to 1")


def derive_markets(matrix: Mapping[Score, float]) -> dict[str, dict[str, float]]:
    """Return 1X2, double chance, O/U 0.5–4.5, BTTS and exact-score probabilities."""
    validate_score_matrix(matrix)
    home = draw = away = btts = 0.0
    totals = {line: 0.0 for line in (0.5, 1.5, 2.5, 3.5, 4.5)}
    exact: dict[str, float] = {}
    for (home_goals, away_goals), probability in matrix.items():
        if home_goals > away_goals:
            home += probability
        elif home_goals == away_goals:
            draw += probability
        else:
            away += probability
        if home_goals > 0 and away_goals > 0:
            btts += probability
        total_goals = home_goals + away_goals
        for line in totals:
            if total_goals > line:
                totals[line] += probability
        exact[f"{home_goals}-{away_goals}"] = probability

    result = {
        "match_result_1x2": {"home": home, "draw": draw, "away": away},
        "double_chance": {"1x": home + draw, "x2": draw + away, "12": home + away},
        "btts": {"yes": btts, "no": 1.0 - btts},
        "goals_totals": {
            f"over_{str(line).replace('.', '_')}": probability
            for line, probability in totals.items()
        } | {
            f"under_{str(line).replace('.', '_')}": 1.0 - probability
            for line, probability in totals.items()
        },
        "correct_score": exact,
    }
    return result
