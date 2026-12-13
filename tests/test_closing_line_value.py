from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from omegaplus_engine.data.market_odds import MarketQuote
from omegaplus_engine.data.closing_line_value import calculate_closing_line_value


UTC = timezone.utc
T0 = datetime(2025, 8, 1, 14, tzinfo=UTC)


def quote(*, phase="snapshot", odds="2.0", minute=0, bookmaker="book-a", line="2.5", selection="over"):
    quoted = T0 + timedelta(minutes=minute)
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
        retrieved_at_utc=quoted + timedelta(seconds=2),
    )


def test_positive_clv_when_taken_price_beats_closing_price():
    result = calculate_closing_line_value(
        [quote(odds="2.10", minute=10)],
        [quote(phase="closing", odds="1.90", minute=90)],
    )

    assert len(result) == 1
    assert result[0].probability_clv == Decimal(1) / Decimal("1.90") - Decimal(1) / Decimal("2.10")
    assert result[0].odds_clv_pct == Decimal("2.10") / Decimal("1.90") - 1


def test_negative_clv_when_taken_price_is_worse_than_close():
    result = calculate_closing_line_value(
        [quote(odds="1.80", minute=10)],
        [quote(phase="closing", odds="2.00", minute=90)],
    )

    assert result[0].probability_clv < 0
    assert result[0].odds_clv_pct < 0


def test_unmatched_closing_quote_is_reported_by_omission_not_guessed():
    result = calculate_closing_line_value([quote()], [])
    assert result == ()


@pytest.mark.parametrize("field,value", [
    ("bookmaker", "another-book"),
    ("line", "3.5"),
    ("selection", "under"),
])
def test_never_compares_different_bookmaker_or_line_or_selection(field, value):
    close = quote(phase="closing", **{field: value}, minute=90)
    assert calculate_closing_line_value([quote()], [close]) == ()


def test_closing_quote_must_not_precede_decision_quote():
    with pytest.raises(ValueError, match="cannot precede"):
        calculate_closing_line_value(
            [quote(minute=20)],
            [quote(phase="closing", minute=10)],
        )


def test_rejects_duplicate_closing_identity():
    with pytest.raises(ValueError, match="multiple closing quotes"):
        calculate_closing_line_value(
            [quote()],
            [quote(phase="closing", odds="1.9", minute=90),
             quote(phase="closing", odds="1.8", minute=91)],
        )


def test_rejects_non_closing_quote_in_close_input():
    with pytest.raises(ValueError, match="closing phase"):
        calculate_closing_line_value([quote()], [quote(phase="snapshot", minute=90)])


def test_rejects_duplicate_decision_identity():
    with pytest.raises(ValueError, match="duplicate decision"):
        calculate_closing_line_value([quote(), quote(minute=1)], [quote(phase="closing", minute=90)])
