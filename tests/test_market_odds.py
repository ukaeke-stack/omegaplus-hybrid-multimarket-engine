from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from omegaplus_engine.data.market_odds import (
    MarketQuote,
    implied_probability,
    load_market_quotes_csv,
    market_overround,
    parse_market_quote_rows,
    select_quotes_as_of,
)


UTC = timezone.utc
T0 = datetime(2025, 8, 1, 14, tzinfo=UTC)
RETRIEVED = T0 + timedelta(seconds=5)


def quote(
    selection="over", odds="1.90", quoted=T0, phase="snapshot",
    line="2.5", bookmaker="book-a",
):
    return MarketQuote(
        match_id="m1",
        source="licensed-feed",
        bookmaker=bookmaker,
        market="total_goals",
        selection=selection,
        period="full_time",
        line=Decimal(line) if line is not None else None,
        decimal_odds=Decimal(odds),
        quote_phase=phase,
        quoted_at_utc=quoted,
        retrieved_at_utc=max(RETRIEVED, quoted),
    )


def row(**overrides):
    values = {
        "match_id": "m1",
        "source": "licensed-feed",
        "bookmaker": "book-a",
        "market": "total_goals",
        "selection": "over",
        "period": "full_time",
        "line": "2.5",
        "decimal_odds": "1.90",
        "quote_phase": "snapshot",
        "quoted_at_utc": "2025-08-01T14:00:00Z",
        "retrieved_at_utc": "2025-08-01T14:00:05Z",
    }
    values.update(overrides)
    return values


def test_market_quote_csv_round_trip(tmp_path):
    path = tmp_path / "odds.csv"
    path.write_text(
        "match_id,source,bookmaker,market,selection,period,line,decimal_odds,"
        "quote_phase,quoted_at_utc,retrieved_at_utc\n"
        "m1,licensed-feed,book-a,total_goals,over,full_time,2.5,1.90,snapshot,"
        "2025-08-01T14:00:00Z,2025-08-01T14:00:05Z\n",
        encoding="utf-8",
    )

    quotes = load_market_quotes_csv(path)

    assert len(quotes) == 1
    assert quotes[0].line == Decimal("2.5")
    assert quotes[0].decimal_odds == Decimal("1.90")


def test_market_quote_parser_rejects_duplicate_observation():
    with pytest.raises(ValueError, match="duplicate market quote"):
        parse_market_quote_rows([row(), row()])


def test_market_quote_rejects_odds_at_or_below_one():
    with pytest.raises(ValueError, match="greater than 1"):
        quote(odds="1.00")


def test_market_quote_rejects_retrieval_before_quote_time():
    with pytest.raises(ValueError, match="cannot precede"):
        MarketQuote(
            match_id="m1", source="s", bookmaker="b", market="m",
            selection="yes", period="full_time", line=None,
            decimal_odds=Decimal("2.0"), quote_phase="snapshot",
            quoted_at_utc=T0, retrieved_at_utc=T0 - timedelta(seconds=1),
        )


def test_as_of_selection_uses_quote_time_not_retrieval_time():
    old = quote(odds="2.0", quoted=T0)
    later = quote(odds="1.8", quoted=T0 + timedelta(minutes=10))
    selected = select_quotes_as_of(
        [old, later], T0 + timedelta(minutes=5)
    )

    assert len(selected) == 1
    assert selected[0].decimal_odds == Decimal("2.0")


def test_as_of_selection_uses_latest_visible_quote_per_selection():
    old = quote(odds="2.0", quoted=T0)
    new = quote(odds="1.8", quoted=T0 + timedelta(minutes=2))
    selected = select_quotes_as_of([old, new], T0 + timedelta(minutes=5))

    assert len(selected) == 1
    assert selected[0].decimal_odds == Decimal("1.8")


def test_as_of_selection_excludes_in_play_by_default():
    live = quote(phase="in_play")
    assert select_quotes_as_of([live], T0 + timedelta(minutes=1)) == ()


def test_same_timestamp_conflicting_prices_fail_closed():
    first = quote(odds="2.0")
    second = quote(odds="1.8")
    with pytest.raises(ValueError, match="conflicting odds"):
        select_quotes_as_of([first, second], T0)


def test_implied_probability_and_overround_are_decimal_based():
    over = quote(selection="over", odds="1.90")
    under = quote(selection="under", odds="1.90")

    assert implied_probability(Decimal("2.0")) == Decimal("0.5")
    assert abs(market_overround([over, under]) - (Decimal(1) / Decimal(19))) < Decimal("1e-26")


def test_overround_rejects_quotes_from_different_snapshots():
    with pytest.raises(ValueError, match="one bookmaker market snapshot"):
        market_overround([
            quote(selection="over"),
            quote(selection="under", bookmaker="another-book"),
        ])


def test_overround_rejects_duplicate_selection():
    with pytest.raises(ValueError, match="duplicate selections"):
        market_overround([
            quote(selection="over"),
            quote(selection="over", odds="2.1"),
        ])


def test_explicit_empty_allowed_phase_set_selects_no_quotes():
    assert select_quotes_as_of(
        [quote()], T0 + timedelta(minutes=1), allowed_phases=set()
    ) == ()


def test_overround_rejects_different_quote_timestamps():
    with pytest.raises(ValueError, match="one bookmaker market snapshot"):
        market_overround([
            quote(selection="over", quoted=T0),
            quote(selection="under", quoted=T0 + timedelta(seconds=1)),
        ])
