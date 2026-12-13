from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.markets.contracts import Prediction, PredictionRequest
from omegaplus_engine.markets.registry import MARKET_REGISTRY, MarketStatus, get_market, markets_by_status


NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def test_registry_declares_major_market_families_without_claiming_all_are_live():
    assert {"over_2_5", "match_result_1x2", "double_chance", "btts", "correct_score",
            "half_time_result", "asian_handicap", "corners", "cards"} <= set(MARKET_REGISTRY)
    assert get_market("over_2_5").status is MarketStatus.EXPERIMENTAL
    assert get_market("corners").status is MarketStatus.PLANNED
    assert markets_by_status(MarketStatus.PLANNED)


def test_unknown_market_fails_clearly():
    with pytest.raises(KeyError, match="Unknown market_id"):
        get_market("made_up_market")


def test_request_requires_aware_kickoff():
    with pytest.raises(ValueError, match="timezone-aware"):
        PredictionRequest("fixture-1", "over_2_5", datetime(2026, 12, 1))


def test_experimental_binary_prediction_is_valid():
    prediction = Prediction(
        match_id="fixture-1", market_id="over_2_5",
        probabilities={"yes": 0.61, "no": 0.39}, generated_at_utc=NOW,
        model_id="over25-poisson", model_version="0.1",
        fit_cutoff_utc=NOW - timedelta(days=1),
        dataset_fingerprint="sha256:abc", feature_version="features-v1",
        probability_kind="binary",
    )
    assert prediction.probabilities["yes"] == 0.61


def test_categorical_prediction_must_sum_to_one():
    with pytest.raises(ValueError, match="sum to 1"):
        Prediction(
            match_id="fixture-1", market_id="over_2_5",
            probabilities={"over": 0.6, "under": 0.3},
            generated_at_utc=NOW, model_id="m", model_version="1",
            fit_cutoff_utc=NOW - timedelta(days=1),
            dataset_fingerprint="sha256:abc", feature_version="v1",
        )


def test_planned_market_cannot_emit_prediction():
    with pytest.raises(ValueError, match="not enabled"):
        Prediction(
            match_id="fixture-1", market_id="corners",
            probabilities={"over": 0.5}, generated_at_utc=NOW,
            model_id="corners-model", model_version="0.1",
            fit_cutoff_utc=NOW - timedelta(days=1),
            dataset_fingerprint="sha256:abc", feature_version="v1",
        )



def test_event_set_probabilities_are_individually_valid_without_summing_to_one():
    prediction = Prediction(
        match_id="fixture-2", market_id="over_2_5",
        probabilities={"over_0_5": 0.91, "over_1_5": 0.78, "over_2_5": 0.61},
        generated_at_utc=NOW, model_id="goals-model", model_version="0.1",
        fit_cutoff_utc=NOW - timedelta(days=1),
        dataset_fingerprint="sha256:abc", feature_version="v1",
        probability_kind="event_set",
    )
    assert prediction.probabilities["over_2_5"] == 0.61


def test_binary_distribution_requires_two_outcomes():
    with pytest.raises(ValueError, match="exactly two"):
        Prediction(
            match_id="fixture-3", market_id="over_2_5",
            probabilities={"yes": 0.6}, generated_at_utc=NOW,
            model_id="m", model_version="1",
            fit_cutoff_utc=NOW - timedelta(days=1),
            dataset_fingerprint="sha256:abc", feature_version="v1",
            probability_kind="binary",
        )
