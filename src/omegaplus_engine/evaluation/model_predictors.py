"""Adapters that run the engine's statistical models inside walk-forward evaluation."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.evaluation.walk_forward import FixtureContext
from omegaplus_engine.models.dixon_coles import dixon_coles_probabilities
from omegaplus_engine.models.expected_goals import fit_expected_goals_model
from omegaplus_engine.models.hybrid import hybrid_multimarket_probabilities

ModelName = Literal["poisson", "dixon_coles", "hybrid"]


def make_model_predictor(
    model_name: ModelName,
    *,
    rho: float = 0.0,
    dixon_coles_weight: float = 0.5,
):
    """Create a predictor callback; each fixture refits on its eligible history.

    The Poisson reference is Dixon-Coles with rho=0. The Dixon-Coles and hybrid
    configurations are explicit fixed parameters, not learned or tuned here.
    """
    if model_name not in ("poisson", "dixon_coles", "hybrid"):
        raise ValueError("model_name must be poisson, dixon_coles, or hybrid")

    def predict(history: tuple[MatchRecord, ...], fixture: FixtureContext) -> Mapping[str, Any]:
        fitted = fit_expected_goals_model(history, fit_cutoff_utc=fixture.kickoff_utc)
        rates = fitted.predict(
            home_team=fixture.home_team,
            away_team=fixture.away_team,
            competition=fixture.competition,
        )
        home_rate = rates["home_expected_goals"]
        away_rate = rates["away_expected_goals"]
        if model_name == "poisson":
            result = dixon_coles_probabilities(home_rate, away_rate, rho=0.0)
        elif model_name == "dixon_coles":
            result = dixon_coles_probabilities(home_rate, away_rate, rho=rho)
        else:
            result = hybrid_multimarket_probabilities(
                home_rate,
                away_rate,
                rho=rho,
                dixon_coles_weight=dixon_coles_weight,
            )
        return {
            **result["probabilities"],
            "_model": model_name,
            "_training_rows": fitted.training_rows,
            "_fit_cutoff_utc": rates["fit_cutoff_utc"],
        }

    return predict
