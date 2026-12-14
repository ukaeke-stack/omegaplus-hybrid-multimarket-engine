"""Exact market-to-specialist routing with no cross-market fallback."""
from __future__ import annotations

from typing import Mapping, Protocol

from omegaplus_engine.markets.catalog import get_market
from omegaplus_engine.markets.contracts import Prediction, PredictionRequest


class SpecialistMarketModel(Protocol):
    market_id: str

    def predict(self, request: PredictionRequest) -> Prediction: ...


class MarketModelRouter:
    def __init__(self, models: Mapping[str, SpecialistMarketModel], *, allow_research: bool = False):
        self._models = dict(models)
        self._allow_research = allow_research
        for market_id, model in self._models.items():
            market = get_market(market_id)
            if model.market_id != market_id:
                raise ValueError(f"Model market_id does not match registry key {market_id}")
            if market.status == "planned":
                raise ValueError(f"Market {market_id} is planned and cannot be registered")
            if market.status == "research" and not allow_research:
                raise ValueError(f"Market {market_id} is research-only; set allow_research=True explicitly")

    @property
    def supported_market_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._models))

    def predict(self, request: PredictionRequest) -> Prediction:
        market = get_market(request.market_id)
        if market.status == "planned":
            raise ValueError(f"Market {request.market_id} is not enabled for predictions")
        if market.status == "research" and not self._allow_research:
            raise ValueError(f"Market {request.market_id} is research-only")
        model = self._models.get(request.market_id)
        if model is None:
            raise LookupError(f"No specialist model registered for {request.market_id}")
        prediction = model.predict(request)
        if prediction.market_id != request.market_id or prediction.match_id != request.match_id:
            raise ValueError("Specialist model returned a prediction for a different match or market")
        if prediction.generated_at_utc >= request.kickoff_utc:
            raise ValueError("Prediction was generated after kickoff")
        if prediction.fit_cutoff_utc >= request.kickoff_utc:
            raise ValueError("Model fit cutoff must be earlier than kickoff")
        return prediction
