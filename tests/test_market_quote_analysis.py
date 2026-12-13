from datetime import datetime, timezone
from decimal import Decimal

import pytest

from omegaplus_engine.data.market_odds import MarketQuote
from omegaplus_engine.data.market_quote_analysis import compare_quote_snapshot_to_model


T = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)


def q(selection, odds, **changes):
    values = dict(
        match_id="fixture-1", source="feed-a", bookmaker="book-a",
        market="match_winner", selection=selection, period="full_time",
        line=None, decimal_odds=Decimal(str(odds)), quote_phase="snapshot",
        quoted_at_utc=T, retrieved_at_utc=T,
    )
    values.update(changes)
    return MarketQuote(**values)


def test_quote_snapshot_flows_into_model_market_comparison():
    result = compare_quote_snapshot_to_model(
        {"home": 0.50, "draw": 0.25, "away": 0.25},
        [q("home", 2.0), q("draw", 3.5), q("away", 4.0)],
    )
    assert result["snapshot"]["bookmaker"] == "book-a"
    assert result["snapshot"]["outcome_count"] == 3
    assert result["de_vig_method"] == "proportional_overround_normalization"
    assert result["comparisons"]["home"]["expected_net_return_per_unit"] == pytest.approx(0.0)


def test_rejects_incomplete_model_outcome_set():
    with pytest.raises(ValueError, match="outcomes must match"):
        compare_quote_snapshot_to_model({"home": 0.6, "away": 0.4}, [q("home", 2), q("draw", 3), q("away", 4)])


@pytest.mark.parametrize("changes", [
    {"bookmaker": "book-b"},
    {"market": "double_chance"},
    {"period": "first_half"},
    {"quote_phase": "closing"},
    {
        "quoted_at_utc": datetime(2026, 1, 1, 12, 1, tzinfo=timezone.utc),
        "retrieved_at_utc": datetime(2026, 1, 1, 12, 1, tzinfo=timezone.utc),
    },
])
def test_rejects_mixed_snapshot_identity(changes):
    with pytest.raises(ValueError, match="one exact"):
        compare_quote_snapshot_to_model(
            {"home": 0.5, "draw": 0.25, "away": 0.25},
            [q("home", 2), q("draw", 3, **changes), q("away", 4)],
        )


def test_rejects_duplicate_selection():
    with pytest.raises(ValueError, match="duplicate outcome"):
        compare_quote_snapshot_to_model(
            {"home": 0.5, "draw": 0.25, "away": 0.25},
            [q("home", 2), q("home", 2.1), q("away", 4)],
        )


def test_rejects_in_play_quotes():
    with pytest.raises(ValueError, match="in-play"):
        compare_quote_snapshot_to_model(
            {"home": 0.5, "draw": 0.25, "away": 0.25},
            [q("home", 2, quote_phase="in_play"), q("draw", 3), q("away", 4)],
        )
