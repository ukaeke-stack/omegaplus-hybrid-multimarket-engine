"""Hybrid ensemble combining complete Poisson and Dixon-Coles score distributions."""
from __future__ import annotations

import math
from datetime import datetime
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.dixon_coles import (
    TEAM_TOTAL_LINES, TOTAL_LINES, dixon_coles_scoreline_distribution,
)
from omegaplus_engine.models.expected_goals import fit_expected_goals_model


def _weight(value: float) -> float:
    if isinstance(value, bool):
        raise ValueError("dixon_coles_weight must be in [0, 1]")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("dixon_coles_weight must be in [0, 1]") from exc
    if not math.isfinite(result) or not 0.0 <= result <= 1.0:
        raise ValueError("dixon_coles_weight must be in [0, 1]")
    return result


def _markets(scores: list[dict]) -> dict[str, float]:
    markets: dict[str, float] = {}
    total_mass: dict[int, float] = {}
    home_marginal: dict[int, float] = {}
    away_marginal: dict[int, float] = {}
    home_win = draw = away_win = btts = odd = 0.0
    for item in scores:
        home, away = (int(part) for part in item["score"].split("-"))
        p = item["probability"]
        if home > away:
            home_win += p
        elif home == away:
            draw += p
        else:
            away_win += p
        if home and away:
            btts += p
        if (home + away) % 2:
            odd += p
        total_mass[home + away] = total_mass.get(home + away, 0.0) + p
        home_marginal[home] = home_marginal.get(home, 0.0) + p
        away_marginal[away] = away_marginal.get(away, 0.0) + p
    markets.update({
        "home_win": home_win, "draw": draw, "away_win": away_win,
        "double_chance_1x": home_win + draw,
        "double_chance_12": home_win + away_win,
        "double_chance_x2": draw + away_win,
        "btts_yes": btts, "btts_no": 1.0 - btts,
        "total_goals_odd": odd, "total_goals_even": 1.0 - odd,
    })
    for line in TOTAL_LINES:
        key = str(line).replace(".", "_")
        under = sum(p for goals, p in total_mass.items() if goals < line)
        markets[f"under_{key}"] = under
        markets[f"over_{key}"] = 1.0 - under
    for side, marginal in (("home", home_marginal), ("away", away_marginal)):
        for line in TEAM_TOTAL_LINES:
            key = str(line).replace(".", "_")
            under = sum(p for goals, p in marginal.items() if goals < line)
            markets[f"{side}_under_{key}"] = under
            markets[f"{side}_over_{key}"] = 1.0 - under
    return markets


def hybrid_multimarket_probabilities(
    home_expected_goals: float,
    away_expected_goals: float,
    *,
    rho: float = 0.0,
    dixon_coles_weight: float = 0.5,
) -> dict:
    """Blend complete scoreline distributions, then derive every market."""
    weight = _weight(dixon_coles_weight)
    base = dixon_coles_scoreline_distribution(home_expected_goals, away_expected_goals, rho=0.0)
    adjusted = dixon_coles_scoreline_distribution(home_expected_goals, away_expected_goals, rho=rho)
    adjusted_by_score = {item["score"]: item["probability"] for item in adjusted}
    scores = [
        {
            "score": item["score"],
            "probability": (1.0 - weight) * item["probability"] + weight * adjusted_by_score[item["score"]],
        }
        for item in base
    ]
    probabilities = _markets(scores)
    scores.sort(key=lambda item: item["probability"], reverse=True)
    return {
        "expected_goals": {
            "home": float(home_expected_goals), "away": float(away_expected_goals),
            "total": float(home_expected_goals) + float(away_expected_goals),
        },
        "probabilities": {key: round(value, 10) for key, value in probabilities.items()},
        "top_correct_scores": [
            {"score": item["score"], "probability": round(item["probability"], 10)}
            for item in scores[:10]
        ],
        "components": {
            "independent_poisson_weight": 1.0 - weight,
            "dixon_coles_weight": weight,
            "rho": float(rho),
        },
        "method": "hybrid_independent_poisson_dixon_coles",
        "training_status": "configured_ensemble_not_trained",
    }


def predict_fixture_hybrid(
    history: Iterable[MatchRecord], *, fit_cutoff_utc: datetime,
    home_team: str, away_team: str, competition: str,
    rho: float = 0.0, dixon_coles_weight: float = 0.5,
) -> dict:
    """Fit expected-goals rates strictly before cutoff, then price one fixture."""
    model = fit_expected_goals_model(history, fit_cutoff_utc=fit_cutoff_utc)
    rates = model.predict(home_team=home_team, away_team=away_team, competition=competition)
    result = hybrid_multimarket_probabilities(
        rates["home_expected_goals"], rates["away_expected_goals"],
        rho=rho, dixon_coles_weight=dixon_coles_weight,
    )
    result["fit_metadata"] = {
        "fit_cutoff_utc": rates["fit_cutoff_utc"],
        "training_rows": rates["training_rows"],
        "competition_prior": rates["competition_prior"],
    }
    return result
