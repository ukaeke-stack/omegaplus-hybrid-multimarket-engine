from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.markets.catalog import get_market, list_markets
from omegaplus_engine.markets.contracts import Prediction, PredictionRequest, _validated_probabilities
from omegaplus_engine.markets.catalog import MarketDefinition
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
    with pytest.raises(ValueError, match="complete market outcome universe"):
        Prediction(probabilities={"over": 1.0}, **base)


def test_prediction_rejects_naive_timestamps():
    with pytest.raises(ValueError, match="timezone-aware"):
        PredictionRequest("m1", "over_2_5", datetime(2026, 12, 20, 15))


def test_prediction_probability_mapping_is_immutable():
    base = dict(
        match_id="m1", market_id="over_2_5",
        generated_at_utc=KICKOFF - timedelta(hours=1), model_id="m",
        model_version="1", fit_cutoff_utc=KICKOFF - timedelta(days=1),
        dataset_fingerprint="sha256:test", feature_version="v1",
    )
    source = {"over": 0.7, "under": 0.3}
    prediction = Prediction(probabilities=source, **base)
    source["over"] = 0.99
    assert prediction.probabilities["over"] == 0.7
    with pytest.raises(TypeError):
        prediction.probabilities["over"] = 0.5


def test_event_set_requires_complete_outcome_universe_without_false_normalization():
    market = MarketDefinition(
        market_id="test_double_chance", label="Test double chance",
        family="result",
        outcomes=("home_or_draw", "draw_or_away", "home_or_away"),
        probability_kind="event_set", status="research",
        settlement_basis="regulation time", description="overlapping events",
    )
    values = _validated_probabilities(
        market,
        {"home_or_draw": 0.72, "draw_or_away": 0.61, "home_or_away": 0.67},
    )
    assert sum(values.values()) > 1.0
    with pytest.raises(ValueError, match="complete market outcome universe"):
        _validated_probabilities(
            market, {"home_or_draw": 0.72, "draw_or_away": 0.61}
        )


def test_prediction_rejects_non_mapping_probability_payload():
    base = dict(
        match_id="m1", market_id="over_2_5",
        generated_at_utc=KICKOFF - timedelta(hours=1), model_id="m",
        model_version="1", fit_cutoff_utc=KICKOFF - timedelta(days=1),
        dataset_fingerprint="sha256:test", feature_version="v1",
    )
    with pytest.raises(ValueError, match="must be a mapping"):
        Prediction(probabilities=[("over", 0.7), ("under", 0.3)], **base)
