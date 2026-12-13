"""Run comparable validation-only experiments over explicit model configurations."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from omegaplus_engine.data.availability import ResultAvailability
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.schema_v2 import CanonicalResultVersion
from omegaplus_engine.evaluation.model_predictors import make_model_predictor
from omegaplus_engine.evaluation.selection import (
    BinaryMarket,
    select_validation_candidate,
)
from omegaplus_engine.evaluation.walk_forward import (
    WalkForwardForecast,
    generate_walk_forward_forecasts,
)

ModelName = Literal["poisson", "dixon_coles", "hybrid"]


def run_validation_experiment(
    history: Sequence[MatchRecord],
    validation_fixtures: Sequence[MatchRecord],
    *,
    candidates: Mapping[str, Mapping[str, Any]],
    market: BinaryMarket,
    probability_key: str,
    objective: Literal["log_loss", "brier_score"] = "log_loss",
    minimum_training_rows: int = 1,
    availability_ledger: Sequence[ResultAvailability] | None = None,
    require_result_availability: bool = False,
    result_versions: Sequence[CanonicalResultVersion] | None = None,
) -> dict[str, Any]:
    """Generate all candidate forecasts on identical validation fixtures.

    Candidate configuration schema:
      {"poisson_reference": {"model_name": "poisson"}}
      {"dc_rho_-0.05": {"model_name": "dixon_coles", "rho": -0.05}}
      {"hybrid_rho_-0.05_w_0.5": {
          "model_name": "hybrid", "rho": -0.05,
          "dixon_coles_weight": 0.5}}

    This function accepts only a validation fixture collection. It does not
    accept a test fixture argument, and it never uses validation outcomes to
    fit a model. Outcomes are used only after all forecasts have been generated.
    """
    if not candidates:
        raise ValueError("at least one candidate configuration is required")
    if not validation_fixtures:
        raise ValueError("validation_fixtures must not be empty")

    forecasts: dict[str, list[WalkForwardForecast]] = {}
    normalized_configs: dict[str, dict[str, Any]] = {}
    for name, raw_config in candidates.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("candidate names must be non-empty strings")
        if not isinstance(raw_config, Mapping):
            raise TypeError(f"candidate {name!r} configuration must be a mapping")
        config = dict(raw_config)
        model_name = config.pop("model_name", None)
        rho = config.pop("rho", 0.0)
        weight = config.pop("dixon_coles_weight", 0.5)
        if config:
            raise ValueError(f"candidate {name!r} has unsupported keys: {sorted(config)}")
        if model_name not in ("poisson", "dixon_coles", "hybrid"):
            raise ValueError(f"candidate {name!r} has an unsupported model_name")
        if model_name == "poisson" and "rho" in raw_config:
            raise ValueError("rho is not configurable for the independent Poisson reference")
        if model_name != "hybrid" and "dixon_coles_weight" in raw_config:
            raise ValueError("dixon_coles_weight is only valid for hybrid candidates")

        predictor = make_model_predictor(
            model_name,
            rho=rho,
            dixon_coles_weight=weight,
        )
        forecasts[name] = generate_walk_forward_forecasts(
            history,
            validation_fixtures,
            predictor=predictor,
            minimum_training_rows=minimum_training_rows,
            availability_ledger=availability_ledger,
            require_result_availability=require_result_availability,
            result_versions=result_versions,
        )
        normalized_configs[name] = {
            "model_name": model_name,
            "rho": float(rho),
            **({"dixon_coles_weight": float(weight)} if model_name == "hybrid" else {}),
        }

    selection = select_validation_candidate(
        forecasts,
        probability_key=probability_key,
        market=market,
        objective=objective,
    )
    selection["selected_configuration"] = normalized_configs[
        selection["selected_candidate"]
    ]
    selection["candidate_configurations"] = normalized_configs
    selection["validation_fixture_ids"] = [
        row.match_id for row in forecasts[selection["selected_candidate"]]
    ]
    return selection
