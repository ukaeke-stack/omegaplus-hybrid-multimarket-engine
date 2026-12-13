"""Derive coherent full-time markets from a normalized scoreline matrix.

The matrix is indexed [home_goals][away_goals]. It must represent the full
score space (or a sufficiently wide truncated space whose tail is handled by
the caller). This module contains no fitting or market-odds logic.
"""
from __future__ import annotations

import math
from collections.abc import Sequence


def scoreline_market_probabilities(
    score_matrix: Sequence[Sequence[float]],
    *,
    totals_lines: Sequence[float] = (0.5, 1.5, 2.5, 3.5, 4.5),
    team_goal_lines: Sequence[float] = (0.5, 1.5, 2.5),
    correct_score_max_goals: int = 4,
) -> dict:
    """Return probabilities for common markets, preserving one score distribution."""
    if not score_matrix or not all(isinstance(row, (list, tuple)) and row for row in score_matrix):
        raise ValueError("score_matrix must be a non-empty rectangular matrix")
    width = len(score_matrix[0])
    if any(len(row) != width for row in score_matrix):
        raise ValueError("score_matrix must be rectangular")
    if (isinstance(correct_score_max_goals, bool)
            or not isinstance(correct_score_max_goals, int)
            or not 0 <= correct_score_max_goals <= 20):
        raise ValueError("correct_score_max_goals must be an integer from 0 to 20")

    matrix = []
    for i, row in enumerate(score_matrix):
        values = []
        for j, raw in enumerate(row):
            if isinstance(raw, bool):
                raise ValueError(f"score_matrix[{i}][{j}] must be a finite probability")
            try:
                value = float(raw)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"score_matrix[{i}][{j}] must be a finite probability") from exc
            if not math.isfinite(value) or value < 0 or value > 1:
                raise ValueError(f"score_matrix[{i}][{j}] must be a finite probability in [0, 1]")
            values.append(value)
        matrix.append(values)
    mass = sum(sum(row) for row in matrix)
    if not math.isclose(mass, 1.0, rel_tol=0.0, abs_tol=1e-8):
        raise ValueError("score_matrix probability mass must sum to 1")

    def validate_lines(lines, name):
        result = []
        for line in lines:
            if isinstance(line, bool):
                raise ValueError(f"{name} must contain finite non-negative lines")
            try:
                value = float(line)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"{name} must contain finite non-negative lines") from exc
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must contain finite non-negative lines")
            result.append(value)
        if len(set(result)) != len(result):
            raise ValueError(f"{name} must not contain duplicates")
        return result

    totals = validate_lines(totals_lines, "totals_lines")
    team_lines = validate_lines(team_goal_lines, "team_goal_lines")
    home_win = draw = away_win = btts = 0.0
    home_goals = [0.0] * len(matrix)
    away_goals = [0.0] * width
    total_goals = {}
    correct = {}
    for h, row in enumerate(matrix):
        for a, p in enumerate(row):
            home_goals[h] += p
            away_goals[a] += p
            total_goals[h + a] = total_goals.get(h + a, 0.0) + p
            if h > a:
                home_win += p
            elif h == a:
                draw += p
            else:
                away_win += p
            if h and a:
                btts += p
            if h <= correct_score_max_goals and a <= correct_score_max_goals:
                correct[f"{h}-{a}"] = p

    probabilities = {
        "home_win": home_win,
        "draw": draw,
        "away_win": away_win,
        "double_chance_home_or_draw": home_win + draw,
        "double_chance_draw_or_away": draw + away_win,
        "double_chance_home_or_away": home_win + away_win,
        "draw_no_bet_home": home_win / (home_win + away_win) if home_win + away_win else None,
        "draw_no_bet_away": away_win / (home_win + away_win) if home_win + away_win else None,
        "both_teams_to_score_yes": btts,
        "both_teams_to_score_no": 1.0 - btts,
    }
    for line in totals:
        key = str(line).replace(".", "_")
        probabilities[f"total_over_{key}"] = sum(p for goals, p in total_goals.items() if goals > line)
        probabilities[f"total_under_{key}"] = sum(p for goals, p in total_goals.items() if goals < line)
        if line.is_integer():
            probabilities[f"total_push_{key}"] = total_goals.get(int(line), 0.0)
    for side, distribution in (("home", home_goals), ("away", away_goals)):
        for line in team_lines:
            key = str(line).replace(".", "_")
            probabilities[f"{side}_team_over_{key}"] = sum(
                p for goals, p in enumerate(distribution) if goals > line
            )
            probabilities[f"{side}_team_under_{key}"] = sum(
                p for goals, p in enumerate(distribution) if goals < line
            )
            if line.is_integer():
                probabilities[f"{side}_team_push_{key}"] = (
                    distribution[int(line)] if int(line) < len(distribution) else 0.0
                )
    correct["other"] = max(0.0, 1.0 - sum(correct.values()))
    return {"probabilities": probabilities, "correct_score": correct}


def independent_poisson_score_matrix(home_expected_goals: float, away_expected_goals: float) -> list[list[float]]:
    """Build a normalized independent-Poisson score matrix for evaluation."""
    from omegaplus_engine.models.poisson import _goal_limit, _validate_rate, poisson_pmf

    home = _validate_rate(home_expected_goals, "home_expected_goals")
    away = _validate_rate(away_expected_goals, "away_expected_goals")
    home_values = [poisson_pmf(home, goals) for goals in range(_goal_limit(home) + 1)]
    away_values = [poisson_pmf(away, goals) for goals in range(_goal_limit(away) + 1)]
    matrix = [[ph * pa for pa in away_values] for ph in home_values]
    mass = sum(sum(row) for row in matrix)
    return [[value / mass for value in row] for row in matrix]
