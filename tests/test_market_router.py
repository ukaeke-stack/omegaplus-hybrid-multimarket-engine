from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.markets.contracts import Prediction, PredictionRequest
from omegaplus_engine.markets.router import MarketModelRouter


UTC = timezone.utc
KICKOFF = datetime(2026, 12, 20, 15, tzinfo=UTC)


class DummyOver25Model:
    market_id = "over_2_5"
    model_id = "dummy-over25"
    model_version = "test"

    def predict(self, request):
        return Prediction(
            match_id=request.match_id,
            market_id=self.market_id,
            probabilities={"over": 0.6, "under": 0.4},
            generated_at_utc=KICKOFF - timedelta(hours=2),
            model_id=self.model_id,
            model_version=self.model_version,
            fit_cutoff_utc=KICKOFF - timedelta(days=2),
            dataset_fingerprint="sha256:test",
            feature_version="test-v1",
            probability_kind="binary",
        )


def test_router_dispatches_to_the_requested_specialist():
    router = MarketModelRouter({"over_2_5": DummyOver25Model()})
    result = router.predict(PredictionRequest("m-1", "over_2_5", KICKOFF))
    assert result.match_id == "m-1"
    assert router.supported_market_ids == ("over_2_5",)


def test_router_does_not_fall_back_to_another_market_model():
    router = MarketModelRouter({"over_2_5": DummyOver25Model()})
    with pytest.raises(LookupError, match="No specialist model"):
        router.predict(PredictionRequest("m-2", "match_result_1x2", KICKOFF))


def test_router_rejects_planned_market_even_if_requested():
    router = MarketModelRouter({"over_2_5": DummyOver25Model()})
    with pytest.raises(ValueError, match="not enabled"):
        router.predict(PredictionRequest("m-3", "corners", KICKOFF))


def test_router_rejects_model_registered_under_wrong_market():
    class WrongMarket(DummyOver25Model):
        market_id = "match_result_1x2"

    with pytest.raises(ValueError, match="not match"):
        MarketModelRouter({"over_2_5": WrongMarket()})
