from datetime import datetime, timedelta, timezone
from dataclasses import replace

from omegaplus_engine.markets.catalog import get_market
from omegaplus_engine.markets.contracts import Prediction


def test_double_chance_catalogue_marks_overlapping_events():
    market = get_market("double_chance")
    assert market.probability_kind == "event_set"
    assert "overlapping" in market.description


def test_event_set_probabilities_do_not_have_to_sum_to_one(monkeypatch):
    import omegaplus_engine.markets.contracts as contracts

    base = get_market("over_2_5")
    definition = replace(base, market_id="test_event_set",
                         outcomes=("home_or_draw", "draw_or_away", "home_or_away"),
                         probability_kind="event_set")
    monkeypatch.setattr(contracts, "get_market", lambda market_id: definition)
    kickoff = datetime(2026, 12, 20, 15, tzinfo=timezone.utc)
    prediction = Prediction(
        match_id="m1", market_id="test_event_set",
        probabilities={"home_or_draw": 0.72, "draw_or_away": 0.68, "home_or_away": 0.55},
        generated_at_utc=kickoff - timedelta(hours=1), model_id="m",
        model_version="1", fit_cutoff_utc=kickoff - timedelta(days=1),
        dataset_fingerprint="sha256:test", feature_version="v1",
    )
    assert sum(prediction.probabilities.values()) > 1.0
