"""Adapters that expose existing specialist forecasts through shared contracts."""

from __future__ import annotations

from omegaplus_engine.markets.contracts import Prediction
from omegaplus_engine.validation.walk_forward import Over25Forecast


def over25_forecast_to_prediction(
    forecast: Over25Forecast,
    *,
    model_id: str,
    model_version: str,
    dataset_fingerprint: str,
    feature_version: str,
) -> Prediction:
    """Convert a validated legacy Over 2.5 forecast to the common contract.

    Provenance fields are required from the caller; this adapter will not invent
    a dataset fingerprint or claim a model version that the forecast did not carry.
    """
    return Prediction(
        match_id=forecast.match_id,
        market_id="over_2_5",
        probabilities={
            "over": float(forecast.probability),
            "under": 1.0 - float(forecast.probability),
        },
        generated_at_utc=forecast.forecast_generated_at_utc,
        model_id=model_id,
        model_version=model_version,
        fit_cutoff_utc=forecast.model_fit_cutoff_utc,
        dataset_fingerprint=dataset_fingerprint,
        feature_version=feature_version,
        status="experimental",
        probability_kind="binary",
        metadata={"kickoff_utc": forecast.kickoff_utc.isoformat()},
    )
