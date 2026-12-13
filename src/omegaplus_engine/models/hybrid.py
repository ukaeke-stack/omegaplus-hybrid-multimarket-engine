"""Hybrid ensemble combining independent Poisson and Dixon-Coles outputs."""
from __future__ import annotations

import math
from datetime import datetime
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.dixon_coles import dixon_coles_probabilities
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


def hybrid_multimarket_probabilities(
    home_expected_goals: float,
    away_expected_goals: float,
    *,
    rho: float = 0.0,
    dixon_coles_weight: float = 0.5,
) -> dict:
    """Blend independent-Poisson and Dixon-Coles market distributions.

    The weight is an explicit configuration parameter, not a learned value.
    Estimate/tune it only inside chronological training/validation windows.
    """
    weight = _weight(dixon_coles_weight)
    independent = dixon_coles_probabilities(home_expected_goals, away_expected_goals, rho=0.0)
    adjusted = dixon_coles_probabilities(home_expected_goals, away_expected_goals, rho=rho)
    base = independent["probabilities"]
    correction = adjusted["probabilities"]
    probabilities = {
        key: round((1.0 - weight) * base[key] + weight * correction[key], 10)
        for key in base
    }

    score_base = {item["score"]: item["probability"] for item in independent["top_correct_scores"]}
    score_adjusted = {item["score"]: item["probability"] for item in adjusted["top_correct_scores"]}
    score_keys = set(score_base) | set(score_adjusted)
    scores = [
        {
            "score": score,
            "probability": round(
                (1.0 - weight) * score_base.get(score, 0.0)
                + weight * score_adjusted.get(score, 0.0),
                10,
            ),
        }
        for score in score_keys
    ]
    scores.sort(key=lambda item: item["probability"], reverse=True)
    return {
        "expected_goals": independent["expected_goals"],
        "probabilities": probabilities,
        "top_correct_scores": scores[:10],
        "components": {
            "independent_poisson_weight": 1.0 - weight,
            "dixon_coles_weight": weight,
            "rho": float(rho),
        },
        "method": "hybrid_independent_poisson_dixon_coles",
        "training_status": "configured_ensemble_not_trained",
    }


def predict_fixture_hybrid(
    history: Iterable[MatchRecord],
    *,
    fit_cutoff_utc: datetime,
    home_team: str,
    away_team: str,
    competition: str,
    rho: float = 0.0,
    dixon_coles_weight: float = 0.5,
) -> dict:
    """Fit expected-goals rates strictly before cutoff, then price one fixture."""
    model = fit_expected_goals_model(history, fit_cutoff_utc=fit_cutoff_utc)
    rates = model.predict(
        home_team=home_team,
        away_team=away_team,
        competition=competition,
    )
    result = hybrid_multimarket_probabilities(
        rates["home_expected_goals"],
        rates["away_expected_goals"],
        rho=rho,
        dixon_coles_weight=dixon_coles_weight,
    )
    result["fit_metadata"] = {
        "fit_cutoff_utc": rates["fit_cutoff_utc"],
        "training_rows": rates["training_rows"],
        "competition_prior": rates["competition_prior"],
    }
    return result
