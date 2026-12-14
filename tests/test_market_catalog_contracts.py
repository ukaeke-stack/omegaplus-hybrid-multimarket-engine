from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.markets.catalog import get_market, list_markets
from omegaplus_engine.markets.contracts import Prediction, PredictionRequest
from omegaplus_engine.markets.router import MarketModelRouter

UTC = timezone.utc
KICKOFF = datetime(2026, 12, 20, 15, tzinfo=UTC)


class DummyOver25Model:
    market_id = "over_2_5"

    def predict(self, request):
        return Prediction(
            match_id=request.match_id, market_id=self.market_id,
            probabilities={"over": 0.61, "under": 0.39},
            generated_at_utc=KICKOFF - timedelta(hours=2),
            model_id="dummy-over25", model_version="test",
            fit_cutoff_utc=KICKOFF - timedelta(days=2),
            dataset_fingerprint="sha256:test", feature_version="test-v1",
        )


def test_catalog_contains_multiple_market_families_but_only_one_research_market():
    markets = list_markets()
    assert len({market.family for market in markets}) >= 6
    assert [market.market_id for market in list_markets(status="research")] == ["over_2_5"]
    assert get_market("match_result_1x2").outcomes == ("home", "draw", "away")
    assert get_market("both_teams_to_score").outcomes == ("yes", "no")


def test_unknown_market_fails_without_fuzzy_fallback():
    with pytest.raises(KeyError, match="Unknown market_id"):
        get_market("over_2_75")


def test_planned_market_cannot_emit_prediction():
    with pytest.raises(ValueError, match="not enabled"):
        Prediction(
            match_id="m1", market_id="match_result_1x2",
            probabilities={"home": 0.4, "draw": 0.3, "away": 0.3},
            generated_at_utc=KICKOFF - timedelta(hours=1), model_id="m",
            model_version="1", fit_cutoff_utc=KICKOFF - timedelta(days=1),
            dataset_fingerprint="sha256:test", feature_version="v1",
        )


def test_research_market_requires_explicit_router_opt_in():
    with pytest.raises(ValueError, match="research-only"):
        MarketModelRouter({"over_2_5": DummyOver25Model()})
    router = MarketModelRouter({"over_2_5": DummyOver25Model()}, allow_research=True)
    assert router.supported_market_ids == ("over_2_5",)


def test_router_dispatches_exact_specialist_and_rejects_cross_market_fallback():
    router = MarketModelRouter({"over_2_5": DummyOver25Model()}, allow_research=True)
    result = router.predict(PredictionRequest("m1", "over_2_5", KICKOFF))
    assert result.probabilities["over"] == 0.61
    with pytest.raises(ValueError, match="not enabled"):
        router.predict(PredictionRequest("m2", "match_result_1x2", KICKOFF))


def test_binary_probabilities_must_sum_to_one_and_have_both_outcomes():
    base = dict(match_id="m1", market_id="over_2_5", generated_at_utc=KICKOFF - timedelta(hours=1),
                model_id="m", model_version="1", fit_cutoff_utc=KICKOFF - timedelta(days=1),
                dataset_fingerprint="sha256:test", feature_version="v1")
    with pytest.raises(ValueError, match="sum to 1"):
        Prediction(probabilities={"over": 0.7, "under": 0.2}, **base)
    with pytest.raises(ValueError, match="every market outcome"):
        Prediction(probabilities={"over": 1.0}, **base)


def test_prediction_rejects_naive_timestamps():
    with pytest.raises(ValueError, match="timezone-aware"):
        PredictionRequest("m1", "over_2_5", datetime(2026, 12, 20, 15))


def test_router_rejects_prediction_generated_at_exact_kickoff():
    class AtKickoffModel(DummyOver25Model):
        def predict(self, request):
            prediction = super().predict(request)
            return Prediction(
                match_id=prediction.match_id,
                market_id=prediction.market_id,
                probabilities=prediction.probabilities,
                generated_at_utc=KICKOFF,
                model_id=prediction.model_id,
                model_version=prediction.model_version,
                fit_cutoff_utc=prediction.fit_cutoff_utc,
                dataset_fingerprint=prediction.dataset_fingerprint,
                feature_version=prediction.feature_version,
            )

    router = MarketModelRouter({"over_2_5": AtKickoffModel()}, allow_research=True)
    with pytest.raises(ValueError, match="after kickoff"):
        router.predict(PredictionRequest("m1", "over_2_5", KICKOFF))


def test_router_rejects_prediction_generated_one_microsecond_after_kickoff():
    class AfterKickoffModel(DummyOver25Model):
        def predict(self, request):
            prediction = super().predict(request)
            return Prediction(
                match_id=prediction.match_id,
                market_id=prediction.market_id,
                probabilities=prediction.probabilities,
                generated_at_utc=KICKOFF + timedelta(microseconds=1),
                model_id=prediction.model_id,
                model_version=prediction.model_version,
                fit_cutoff_utc=prediction.fit_cutoff_utc,
                dataset_fingerprint=prediction.dataset_fingerprint,
                feature_version=prediction.feature_version,
            )

    router = MarketModelRouter({"over_2_5": AfterKickoffModel()}, allow_research=True)
    with pytest.raises(ValueError, match="after kickoff"):
        router.predict(PredictionRequest("m1", "over_2_5", KICKOFF))
