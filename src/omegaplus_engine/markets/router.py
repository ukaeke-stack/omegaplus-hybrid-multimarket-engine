"""Small dispatch layer that routes each request to its specialist model."""

from __future__ import annotations

from collections.abc import Mapping

from omegaplus_engine.markets.contracts import Prediction, PredictionModel, PredictionRequest
from omegaplus_engine.markets.registry import MarketStatus, get_market


class MarketModelRouter:
    """Dispatch market requests without substituting unrelated models."""

    def __init__(self, models: Mapping[str, PredictionModel]) -> None:
        self._models = dict(models)
        for market_id, model in self._models.items():
            definition = get_market(market_id)
            if definition.status in (MarketStatus.PLANNED, MarketStatus.DISABLED):
                raise ValueError(f"Cannot register a model for unavailable market {market_id!r}")
            if model.market_id != market_id:
                raise ValueError(
                    f"Model market_id {model.market_id!r} does not match registry key {market_id!r}"
                )

    @property
    def supported_market_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._models))

    def predict(self, request: PredictionRequest) -> Prediction:
        definition = get_market(request.market_id)
        if definition.status in (MarketStatus.PLANNED, MarketStatus.DISABLED):
            raise ValueError(f"Market {request.market_id!r} is not enabled")
        model = self._models.get(request.market_id)
        if model is None:
            raise LookupError(f"No specialist model registered for market {request.market_id!r}")
        prediction = model.predict(request)
        if prediction.market_id != request.market_id or prediction.match_id != request.match_id:
            raise ValueError("Specialist model returned a prediction for a different market or match")
        if prediction.generated_at_utc >= request.kickoff_utc:
            raise ValueError("Prediction must be generated before fixture kickoff")
        if prediction.fit_cutoff_utc >= prediction.generated_at_utc:
            raise ValueError("Model fit cutoff must precede prediction generation")
        return prediction
