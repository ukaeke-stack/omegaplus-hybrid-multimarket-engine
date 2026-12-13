from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from omegaplus_engine.data.forecast_registry import ForecastRegistry
from omegaplus_engine.data.market_odds import MarketQuote

T = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
BUNDLE = {
    "fixture": {"fixture_id": "fx-1"}, "generated_at_utc": T.isoformat(),
    "production_approved": False, "model_metadata": {"model": "hybrid"},
    "forecasts": {"match_winner": {
        "outcomes": ["home", "draw", "away"],
        "raw_probabilities": {"home": .5, "draw": .25, "away": .25},
        "probabilities": {"home": .5, "draw": .25, "away": .25},
        "calibration_applied": False, "readiness_status": "shadow_candidate",
        "production_eligible": False,
    }},
}


def quote(selection, odds, *, quoted=T - timedelta(minutes=5), retrieved=None, market="match_winner"):
    return MarketQuote(
        match_id="fx-1", source="feed-a", bookmaker="book-a", market=market,
        selection=selection, period="full_time", line=None,
        decimal_odds=Decimal(str(odds)), quote_phase="snapshot",
        quoted_at_utc=quoted, retrieved_at_utc=retrieved or quoted,
    )


def stored_registry(tmp_path):
    registry = ForecastRegistry(tmp_path / "registry.sqlite")
    forecast_id = registry.register_bundle(
        BUNDLE, model_version="hybrid-v1", kickoff_utc=T + timedelta(hours=2)
    )[0]
    return registry, forecast_id


def test_persists_exact_quote_snapshot_for_forecast(tmp_path):
    registry, forecast_id = stored_registry(tmp_path)
    rows = [quote("home", 2.1), quote("draw", 3.2), quote("away", 3.8)]
    snapshot_id = registry.attach_quote_snapshot(
        forecast_id, rows, expected_selections=("home", "draw", "away")
    )
    assert registry.attach_quote_snapshot(
        forecast_id, rows, expected_selections=("home", "draw", "away")
    ) == snapshot_id
    linked = registry.list_quote_snapshots(forecast_id)
    assert len(linked) == 1
    assert linked[0]["decimal_odds"]["home"] == "2.1"


def test_rejects_quotes_retrieved_after_forecast_cutoff(tmp_path):
    registry, forecast_id = stored_registry(tmp_path)
    rows = [quote(s, o, retrieved=T + timedelta(seconds=1))
            for s, o in (("home", 2.1), ("draw", 3.2), ("away", 3.8))]
    with pytest.raises(ValueError, match="not fully available"):
        registry.attach_quote_snapshot(
            forecast_id, rows, expected_selections=("home", "draw", "away")
        )


def test_rejects_incomplete_or_mixed_timestamp_snapshot(tmp_path):
    registry, forecast_id = stored_registry(tmp_path)
    rows = [quote("home", 2.1), quote("draw", 3.2)]
    with pytest.raises(ValueError, match="exactly one"):
        registry.attach_quote_snapshot(
            forecast_id, rows, expected_selections=("home", "draw", "away")
        )
    rows = [quote("home", 2.1), quote("draw", 3.2),
            quote("away", 3.8, quoted=T - timedelta(minutes=4))]
    with pytest.raises(ValueError, match="exact bookmaker snapshot"):
        registry.attach_quote_snapshot(
            forecast_id, rows, expected_selections=("home", "draw", "away")
        )


def test_rejects_market_or_fixture_mismatch(tmp_path):
    registry, forecast_id = stored_registry(tmp_path)
    rows = [quote(s, o, market="over_2_5")
            for s, o in (("over", 1.8), ("under", 2.0))]
    with pytest.raises(ValueError, match="fixture and market"):
        registry.attach_quote_snapshot(
            forecast_id, rows, expected_selections=("over", "under")
        )


def test_rejects_in_play_quotes(tmp_path):
    registry, forecast_id = stored_registry(tmp_path)
    rows = [MarketQuote(
        match_id="fx-1", source="feed-a", bookmaker="book-a", market="match_winner",
        selection=s, period="full_time", line=None, decimal_odds=Decimal(o),
        quote_phase="in_play", quoted_at_utc=T - timedelta(minutes=5),
        retrieved_at_utc=T - timedelta(minutes=5),
    ) for s, o in (("home", "2.1"), ("draw", "3.2"), ("away", "3.8"))]
    with pytest.raises(ValueError, match="in-play"):
        registry.attach_quote_snapshot(
            forecast_id, rows, expected_selections=("home", "draw", "away")
        )
