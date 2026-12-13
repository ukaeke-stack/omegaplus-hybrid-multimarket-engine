"""Leakage-safe linkage of archived forecasts to bookmaker quote snapshots.

A quote is eligible only when both its provider quote timestamp and our
retrieval timestamp are no later than the forecast decision timestamp.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Iterable, Protocol, Sequence

from omegaplus_engine.data.market_odds import MarketQuote


class ForecastRecord(Protocol):
    match_id: str
    forecast_generated_at_utc: datetime
    source: str
    source_record_id: str


@dataclass(frozen=True, slots=True)
class ForecastQuoteLink:
    """One forecast linked to the latest complete eligible bookmaker snapshot."""

    match_id: str
    forecast_generated_at_utc: object
    forecast_source: str
    forecast_source_record_id: str
    quote_source: str
    bookmaker: str
    market: str
    period: str
    line: Decimal | None
    quote_phase: str
    quoted_at_utc: object
    retrieved_at_utc: object
    quotes: tuple[MarketQuote, ...]


def link_forecasts_to_quote_snapshots_as_of(
    forecasts: Iterable[ForecastRecord],
    quotes: Iterable[MarketQuote],
    *,
    expected_selections: Sequence[str],
) -> tuple[ForecastQuoteLink, ...]:
    """Link each forecast to complete quote books actually available at decision.

    For a quote to be eligible, both quoted_at_utc and retrieved_at_utc must
    be <= forecast_generated_at_utc. This deliberately rejects historical
    quotes bulk-retrieved after the forecast decision: their earlier provider
    timestamp alone does not prove they were available to the model then.

    Only exact timestamp snapshots containing precisely expected_selections
    are considered. For each source/bookmaker/market/period/line/phase, the
    latest complete eligible snapshot is selected. Incomplete books are
    omitted rather than filled from different timestamps.
    """
    expected = tuple(expected_selections)
    if len(expected) < 2 or any(not isinstance(x, str) or not x.strip() for x in expected):
        raise ValueError("expected_selections must contain at least two non-empty identifiers")
    if len(set(expected)) != len(expected):
        raise ValueError("expected_selections must be unique")

    quote_rows = tuple(quotes)
    results: list[ForecastQuoteLink] = []
    for forecast in forecasts:
        decision_timestamp = forecast.forecast_generated_at_utc
        if (
            not isinstance(decision_timestamp, datetime)
            or decision_timestamp.tzinfo is None
            or decision_timestamp.utcoffset() is None
        ):
            raise ValueError("forecast_generated_at_utc must be timezone-aware")
        if not isinstance(forecast.match_id, str) or not forecast.match_id.strip():
            raise ValueError("forecast match_id must be a non-empty string")
        decision_at = decision_timestamp.astimezone(timezone.utc)
        grouped: dict[tuple[object, ...], list[MarketQuote]] = defaultdict(list)
        for quote in quote_rows:
            if quote.match_id != forecast.match_id or quote.quote_phase == "in_play":
                continue
            quoted_at = quote.quoted_at_utc.astimezone(timezone.utc)
            retrieved_at = quote.retrieved_at_utc.astimezone(timezone.utc)
            if quoted_at > decision_at or retrieved_at > decision_at:
                continue
            key = (
                quote.source, quote.bookmaker, quote.market, quote.period,
                quote.line, quote.quote_phase, quoted_at,
            )
            grouped[key].append(quote)

        latest: dict[tuple[object, ...], tuple[MarketQuote, ...]] = {}
        for key, rows in grouped.items():
            selections = [row.selection for row in rows]
            if len(selections) != len(set(selections)) or set(selections) != set(expected):
                continue
            identity = key[:-1]
            snapshot = tuple(sorted(rows, key=lambda row: row.selection))
            previous = latest.get(identity)
            if previous is None or snapshot[0].quoted_at_utc > previous[0].quoted_at_utc:
                latest[identity] = snapshot

        for identity, snapshot in sorted(latest.items(), key=lambda item: tuple(str(x) for x in item[0])):
            first = snapshot[0]
            results.append(ForecastQuoteLink(
                match_id=forecast.match_id,
                forecast_generated_at_utc=forecast.forecast_generated_at_utc,
                forecast_source=forecast.source,
                forecast_source_record_id=forecast.source_record_id,
                quote_source=first.source,
                bookmaker=first.bookmaker,
                market=first.market,
                period=first.period,
                line=first.line,
                quote_phase=first.quote_phase,
                quoted_at_utc=first.quoted_at_utc,
                retrieved_at_utc=max(row.retrieved_at_utc for row in snapshot),
                quotes=snapshot,
            ))
    return tuple(results)
