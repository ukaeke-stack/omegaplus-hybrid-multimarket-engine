"""Bridge timestamped MarketQuote snapshots to model/market comparisons."""
from __future__ import annotations

from collections.abc import Mapping, Sequence

from omegaplus_engine.data.market_odds import MarketQuote
from omegaplus_engine.markets.odds_analysis import compare_model_to_bookmaker


def compare_quote_snapshot_to_model(
    model_probabilities: Mapping[str, float],
    quotes: Sequence[MarketQuote],
) -> dict:
    """Compare model probabilities with one complete, pre-match quote snapshot.

    Every quote must share fixture, source, bookmaker, market, period, line,
    phase and quoted timestamp. The caller is responsible for supplying the
    complete mutually-exclusive outcome set and verifying source provenance.
    """
    items = tuple(quotes)
    if len(items) < 2:
        raise ValueError("at least two outcome quotes are required")
    first = items[0]
    if first.quote_phase == "in_play":
        raise ValueError("in-play quotes are outside this pre-match comparison")
    snapshot_key = (
        first.match_id, first.source, first.bookmaker, first.market,
        first.period, first.line, first.quote_phase, first.quoted_at_utc,
    )
    prices: dict[str, float] = {}
    for quote in items:
        key = (
            quote.match_id, quote.source, quote.bookmaker, quote.market,
            quote.period, quote.line, quote.quote_phase, quote.quoted_at_utc,
        )
        if key != snapshot_key:
            raise ValueError("quotes must belong to one exact bookmaker market snapshot")
        if quote.selection in prices:
            raise ValueError("snapshot contains duplicate outcome selections")
        prices[quote.selection] = float(quote.decimal_odds)

    comparison = compare_model_to_bookmaker(model_probabilities, prices)
    return {
        **comparison,
        "snapshot": {
            "match_id": first.match_id,
            "source": first.source,
            "bookmaker": first.bookmaker,
            "market": first.market,
            "period": first.period,
            "line": str(first.line) if first.line is not None else None,
            "quote_phase": first.quote_phase,
            "quoted_at_utc": first.quoted_at_utc.isoformat(),
            "retrieved_at_utc": max(q.retrieved_at_utc for q in items).isoformat(),
            "outcome_count": len(prices),
        },
    }
