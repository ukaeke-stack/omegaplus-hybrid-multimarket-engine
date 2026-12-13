"""Auditable closing-line value calculations for matched bookmaker quotes.

Only exact fixture/bookmaker/market/selection/period/line identities are
compared. This module reports price movement; it does not establish predictive
skill, expected profit, or a causal advantage.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from omegaplus_engine.data.market_odds import MarketQuote


@dataclass(frozen=True, slots=True)
class ClosingLineValue:
    match_id: str
    source: str
    bookmaker: str
    market: str
    selection: str
    period: str
    line: Decimal | None
    decision_at_utc: object
    closing_at_utc: object
    decision_odds: Decimal
    closing_odds: Decimal
    decision_implied_probability: Decimal
    closing_implied_probability: Decimal
    probability_clv: Decimal
    odds_clv_pct: Decimal


def _identity(quote: MarketQuote) -> tuple[object, ...]:
    return (
        quote.match_id, quote.source, quote.bookmaker, quote.market,
        quote.selection, quote.period, quote.line,
    )


def calculate_closing_line_value(
    decision_quotes: Iterable[MarketQuote],
    closing_quotes: Iterable[MarketQuote],
) -> tuple[ClosingLineValue, ...]:
    """Compare decision-time prices with a same-bookmaker, same-line close.

    A positive probability_clv means the closing market's raw implied
    probability rose relative to the decision quote. A positive odds_clv_pct
    means the decision price was better than the closing price. These are
    descriptive price-movement measures, not de-vigged probabilities.
    """
    decisions = tuple(decision_quotes)
    closes = tuple(closing_quotes)
    close_by_key: dict[tuple[object, ...], MarketQuote] = {}

    for quote in decisions:
        if quote.quote_phase not in {"opening", "snapshot"}:
            raise ValueError("decision quotes must be opening or snapshot phase")
    for quote in closes:
        if quote.quote_phase != "closing":
            raise ValueError("closing quotes must have closing phase")
        key = _identity(quote)
        if key in close_by_key:
            raise ValueError(f"multiple closing quotes for exact market identity: {key}")
        close_by_key[key] = quote

    seen_decisions: set[tuple[object, ...]] = set()
    results: list[ClosingLineValue] = []
    for decision in decisions:
        key = _identity(decision)
        if key in seen_decisions:
            raise ValueError(f"duplicate decision quote for exact market identity: {key}")
        seen_decisions.add(key)
        closing = close_by_key.get(key)
        if closing is None:
            continue
        if closing.quoted_at_utc < decision.quoted_at_utc:
            raise ValueError("closing quote cannot precede the decision quote")
        decision_probability = Decimal(1) / decision.decimal_odds
        closing_probability = Decimal(1) / closing.decimal_odds
        results.append(ClosingLineValue(
            match_id=decision.match_id,
            source=decision.source,
            bookmaker=decision.bookmaker,
            market=decision.market,
            selection=decision.selection,
            period=decision.period,
            line=decision.line,
            decision_at_utc=decision.quoted_at_utc,
            closing_at_utc=closing.quoted_at_utc,
            decision_odds=decision.decimal_odds,
            closing_odds=closing.decimal_odds,
            decision_implied_probability=decision_probability,
            closing_implied_probability=closing_probability,
            probability_clv=closing_probability - decision_probability,
            odds_clv_pct=(decision.decimal_odds / closing.decimal_odds) - Decimal(1),
        ))
    return tuple(sorted(results, key=lambda row: (
        row.match_id, row.bookmaker, row.market, row.period,
        row.line if row.line is not None else Decimal("-Infinity"),
        row.selection,
    )))
