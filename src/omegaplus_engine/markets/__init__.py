"""Market capability registry and shared prediction contracts."""

from omegaplus_engine.markets.adapters import over25_forecast_to_prediction
from omegaplus_engine.markets.contracts import Prediction, PredictionRequest, PredictionModel
from omegaplus_engine.markets.registry import MARKET_REGISTRY, MarketDefinition, MarketStatus, get_market
from omegaplus_engine.markets.router import MarketModelRouter

__all__ = [
    "MARKET_REGISTRY", "MarketDefinition", "MarketStatus", "Prediction",
    "PredictionRequest", "PredictionModel", "get_market", "over25_forecast_to_prediction", "MarketModelRouter",
]
