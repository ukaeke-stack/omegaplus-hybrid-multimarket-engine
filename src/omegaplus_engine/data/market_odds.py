"""Timestamped bookmaker quote contract and as-of selection utilities."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable


REQUIRED_COLUMNS = (
    "match_id",
    "source",
    "bookmaker",
    "market",
    "selection",
    "period",
    "line",
    "decimal_odds",
    "quote_phase",
    "quoted_at_utc",
    "retrieved_at_utc",
)
QUOTE_PHASES = {"opening", "snapshot", "closing", "in_play"}


@dataclass(frozen=True, slots=True)
class MarketQuote:
    """One bookmaker price for one selection at one explicit quote time."""

    match_id: str
    source: str
    bookmaker: str
    market: str
    selection: str
    period: str
    line: Decimal | None
    decimal_odds: Decimal
    quote_phase: str
    quoted_at_utc: datetime
    retrieved_at_utc: datetime

    def __post_init__(self) -> None:
        for field in ("match_id", "source", "bookmaker", "market", "selection", "period"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        if not isinstance(self.quote_phase, str) or self.quote_phase not in QUOTE_PHASES:
            raise ValueError(f"quote_phase must be one of {sorted(QUOTE_PHASES)}")
        if not isinstance(self.decimal_odds, Decimal) or not self.decimal_odds.is_finite():
            raise ValueError("decimal_odds must be a finite Decimal")
        if self.decimal_odds <= Decimal("1"):
            raise ValueError("decimal_odds must be greater than 1")
        if self.line is not None and (
            not isinstance(self.line, Decimal) or not self.line.is_finite()
        ):
            raise ValueError("line must be a finite Decimal or None")
        for field in ("quoted_at_utc", "retrieved_at_utc"):
            value = getattr(self, field)
            if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{field} must be timezone-aware")
        if (
            self.retrieved_at_utc.astimezone(timezone.utc)
            < self.quoted_at_utc.astimezone(timezone.utc)
        ):
            raise ValueError("retrieved_at_utc cannot precede quoted_at_utc")


def _parse_decimal(
    value: str, field: str, line_number: int, *, optional: bool = False
) -> Decimal | None:
    if optional and not value.strip():
        return None
    try:
        parsed = Decimal(value.strip())
    except (InvalidOperation, AttributeError) as exc:
        raise ValueError(f"line {line_number}: {field} must be a decimal number") from exc
    if not parsed.is_finite():
        raise ValueError(f"line {line_number}: {field} must be finite")
    return parsed


def _parse_timestamp(value: str, field: str, line_number: int) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"line {line_number}: {field} must be ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"line {line_number}: {field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def parse_market_quote_rows(rows: Iterable[dict[str, str]]) -> list[MarketQuote]:
    """Parse strict CSV rows and reject duplicate quote observations."""
    quotes: list[MarketQuote] = []
    seen: set[tuple[object, ...]] = set()
    for line_number, row in enumerate(rows, start=2):
        values = {key: (row.get(key) or "").strip() for key in REQUIRED_COLUMNS}
        missing = [key for key, value in values.items() if not value and key != "line"]
        if missing:
            raise ValueError(
                f"line {line_number}: missing required value(s): {', '.join(missing)}"
            )
        line = _parse_decimal(values["line"], "line", line_number, optional=True)
        odds = _parse_decimal(values["decimal_odds"], "decimal_odds", line_number)
        if odds is None:
            raise ValueError(f"line {line_number}: decimal_odds is required")
        quote = MarketQuote(
            match_id=values["match_id"],
            source=values["source"],
            bookmaker=values["bookmaker"],
            market=values["market"],
            selection=values["selection"],
            period=values["period"],
            line=line,
            decimal_odds=odds,
            quote_phase=values["quote_phase"],
            quoted_at_utc=_parse_timestamp(values["quoted_at_utc"], "quoted_at_utc", line_number),
            retrieved_at_utc=_parse_timestamp(
                values["retrieved_at_utc"], "retrieved_at_utc", line_number
            ),
        )
        key = (
            quote.match_id, quote.source, quote.bookmaker, quote.market,
            quote.selection, quote.period, quote.line, quote.quote_phase,
            quote.quoted_at_utc,
        )
        if key in seen:
            raise ValueError(f"line {line_number}: duplicate market quote observation")
        seen.add(key)
        quotes.append(quote)
    return quotes


def load_market_quotes_csv(path: str | Path) -> list[MarketQuote]:
    source_path = Path(path)
    with source_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("market-odds CSV is empty or has no header")
        missing = sorted(set(REQUIRED_COLUMNS) - set(reader.fieldnames))
        if missing:
            raise ValueError(f"market-odds CSV is missing columns: {', '.join(missing)}")
        quotes = parse_market_quote_rows(reader)
    if not quotes:
        raise ValueError("market-odds CSV contains no quote observations")
    return quotes


def select_quotes_as_of(
    quotes: Iterable[MarketQuote],
    cutoff_utc: datetime,
    *,
    allowed_phases: set[str] | None = None,
) -> tuple[MarketQuote, ...]:
    """Select the latest quote per bookmaker/market/selection visible by cutoff.

    The quoted timestamp, not bulk retrieval time, determines temporal
    eligibility. Callers must separately establish that provider timestamps
    are trustworthy; this utility cannot manufacture timestamp provenance.
    """
    if cutoff_utc.tzinfo is None or cutoff_utc.utcoffset() is None:
        raise ValueError("cutoff_utc must be timezone-aware")
    cutoff = cutoff_utc.astimezone(timezone.utc)
    phases = (
        {"opening", "snapshot", "closing"}
        if allowed_phases is None else allowed_phases
    )
    unknown = phases - QUOTE_PHASES
    if unknown:
        raise ValueError(f"unknown quote phases: {sorted(unknown)}")
    latest: dict[tuple[object, ...], MarketQuote] = {}
    for quote in quotes:
        if quote.quote_phase not in phases:
            continue
        if quote.quoted_at_utc.astimezone(timezone.utc) > cutoff:
            continue
        key = (
            quote.match_id, quote.source, quote.bookmaker, quote.market,
            quote.selection, quote.period, quote.line, quote.quote_phase,
        )
        previous = latest.get(key)
        if previous is None or quote.quoted_at_utc > previous.quoted_at_utc:
            latest[key] = quote
        elif (
            quote.quoted_at_utc == previous.quoted_at_utc
            and quote.decimal_odds != previous.decimal_odds
        ):
            raise ValueError("conflicting odds at the same quote timestamp")
    return tuple(sorted(
        latest.values(),
        key=lambda q: (
            q.match_id, q.bookmaker, q.market, q.period,
            q.line if q.line is not None else Decimal("-Infinity"),
            q.selection, q.quote_phase, q.quoted_at_utc,
        ),
    ))


def implied_probability(decimal_odds: Decimal) -> Decimal:
    """Raw bookmaker-implied probability before removing margin."""
    if not isinstance(decimal_odds, Decimal) or not decimal_odds.is_finite() or decimal_odds <= 1:
        raise ValueError("decimal_odds must be a finite Decimal greater than 1")
    return Decimal(1) / decimal_odds


def market_overround(quotes: Iterable[MarketQuote]) -> Decimal:
    """Return sum(1/odds)-1 for one complete mutually-exclusive outcome book.

    This function checks that all supplied quotes belong to the same snapshot.
    It cannot know whether the caller supplied every possible selection; use
    only with a complete outcome set from the same bookmaker and timestamp.
    """
    items = tuple(quotes)
    if len(items) < 2:
        raise ValueError("at least two selections are required to calculate overround")
    first = items[0]
    identity = (
        first.match_id, first.source, first.bookmaker, first.market,
        first.period, first.line, first.quote_phase, first.quoted_at_utc,
    )
    selections: set[str] = set()
    for quote in items:
        current = (
            quote.match_id, quote.source, quote.bookmaker, quote.market,
            quote.period, quote.line, quote.quote_phase, quote.quoted_at_utc,
        )
        if current != identity:
            raise ValueError("overround inputs must belong to one bookmaker market snapshot")
        if quote.selection in selections:
            raise ValueError("overround inputs contain duplicate selections")
        selections.add(quote.selection)
    return sum((implied_probability(q.decimal_odds) for q in items), Decimal(0)) - Decimal(1)
