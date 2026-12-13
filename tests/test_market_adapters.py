from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.markets.adapters import over25_forecast_to_prediction
from omegaplus_engine.validation.walk_forward import Over25Forecast


UTC = timezone.utc
KICKOFF = datetime(2026, 12, 5, 15, tzinfo=UTC)


def test_over25_forecast_adapts_to_common_binary_prediction_contract():
    forecast = Over25Forecast(
        match_id="match-100",
        kickoff_utc=KICKOFF,
        forecast_generated_at_utc=KICKOFF - timedelta(hours=12),
        model_fit_cutoff_utc=KICKOFF - timedelta(days=30),
        probability=0.63,
    )
    prediction = over25_forecast_to_prediction(
        forecast,
        model_id="over25-expected-goals",
        model_version="0.1.0",
        dataset_fingerprint="sha256:dataset",
        feature_version="features-v1",
    )
    assert prediction.market_id == "over_2_5"
    assert prediction.probabilities == pytest.approx({"over": 0.63, "under": 0.37})
    assert prediction.probability_kind == "binary"
    assert prediction.fit_cutoff_utc < prediction.generated_at_utc
    assert prediction.metadata["kickoff_utc"] == KICKOFF.isoformat()


def test_adapter_does_not_accept_missing_provenance():
    forecast = Over25Forecast(
        match_id="match-101",
        kickoff_utc=KICKOFF,
        forecast_generated_at_utc=KICKOFF - timedelta(hours=1),
        model_fit_cutoff_utc=KICKOFF - timedelta(days=1),
        probability=0.5,
    )
    with pytest.raises(ValueError, match="must not be empty"):
        over25_forecast_to_prediction(
            forecast, model_id="m", model_version="1",
            dataset_fingerprint="", feature_version="v1",
        )
