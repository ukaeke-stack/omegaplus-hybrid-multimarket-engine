"""Join point-in-time model probabilities, bookmaker quotes and settled outcomes.

Version 1 intentionally supports only mutually-exclusive, exhaustive
win/loss selections. Pushes, voids, dead heats and split Asian settlements
need separate payout contracts and are rejected rather than approximated.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Iterable, Mapping

from omegaplus_engine.data.forecast_quote_linkage import ForecastQuoteLink
from omegaplus_engine.data.market_odds import MarketQuote
from omegaplus_engine.evaluation.metrics import multiclass_probability_metrics


@dataclass(frozen=True, slots=True)
class ModelMarketForecast:
    match_id: str
    forecast_source_record_id: str
    quote_source: str
    bookmaker: str
    market: str
    period: str
    line: Decimal | None
    quote_phase: str
    quoted_at_utc: datetime
    probabilities: Mapping[str, float]


@dataclass(frozen=True, slots=True)
class SettledMarketOutcome:
    match_id: str
    quote_source: str
    bookmaker: str
    market: str
    period: str
    line: Decimal | None
    quote_phase: str
    quoted_at_utc: datetime
    settled_at_utc: datetime
    settlement_source: str
    settlement_record_id: str
    winning_selection: str
    settlement_type: str = "win_loss"


@dataclass(frozen=True, slots=True)
class MarketEvaluationRow:
    match_id: str
    forecast_source_record_id: str
    quote_source: str
    bookmaker: str
    market: str
    period: str
    line: Decimal | None
    quote_phase: str
    quoted_at_utc: datetime
    settled_at_utc: datetime
    settlement_source: str
    settlement_record_id: str
    selection: str
    model_probability: float
    bookmaker_fair_probability: float
    probability_edge: float
    decimal_odds: Decimal
    expected_net_return_per_unit: float
    won: bool
    realized_net_return_per_unit: Decimal


def _aware(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _snapshot_key(
    match_id: str, source: str, bookmaker: str, market: str, period: str,
    line: Decimal | None, phase: str, quoted_at: datetime,
) -> tuple[object, ...]:
    return (match_id, source, bookmaker, market, period, line, phase, _aware(quoted_at, "quoted_at_utc"))


def evaluate_settled_market_snapshots(
    links: Iterable[ForecastQuoteLink],
    model_forecasts: Iterable[ModelMarketForecast],
    settlements: Iterable[SettledMarketOutcome],
) -> dict:
    """Build a matched evaluation table and explicit coverage accounting.

    A row is emitted only when one forecast/quote link, one probability
    distribution, and one settled outcome share the exact fixture, forecast
    record and quote snapshot identity. Each market must have a complete
    mutually-exclusive selection set. Settlement is supplied by a separate
    source-backed adapter; this function never infers results from odds.

    Expected return is the standard win/loss value p * odds - 1. The realized
    return is odds - 1 for the winning selection and -1 for a losing selection.
    These are per-selection unit-stake diagnostics, not a portfolio strategy.
    """
    link_rows = tuple(links)
    forecast_rows = tuple(model_forecasts)
    settlement_rows = tuple(settlements)

    forecasts_by_key: dict[tuple[object, ...], ModelMarketForecast] = {}
    for row in forecast_rows:
        if not isinstance(row, ModelMarketForecast):
            raise TypeError("model_forecasts must contain ModelMarketForecast records")
        key = (
            row.match_id, row.forecast_source_record_id, row.quote_source,
            row.bookmaker, row.market, row.period, row.line, row.quote_phase,
            _aware(row.quoted_at_utc, "quoted_at_utc"),
        )
        if key in forecasts_by_key:
            raise ValueError(f"duplicate model market forecast: {key}")
        probabilities = row.probabilities
        if not isinstance(probabilities, Mapping) or len(probabilities) < 2:
            raise ValueError("each model forecast must contain at least two selections")
        if any(not isinstance(k, str) or not k.strip() for k in probabilities):
            raise ValueError("model selection identifiers must be non-empty strings")
        values = {}
        for selection, probability in probabilities.items():
            if isinstance(probability, bool):
                raise ValueError("model probabilities must be finite values in [0, 1]")
            try:
                value = float(probability)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("model probabilities must be finite values in [0, 1]") from exc
            if not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError("model probabilities must be finite values in [0, 1]")
            values[selection] = value
        if not math.isclose(sum(values.values()), 1.0, rel_tol=0.0, abs_tol=1e-6):
            raise ValueError("model probabilities must sum to one")
        forecasts_by_key[key] = row

    settlements_by_key: dict[tuple[object, ...], SettledMarketOutcome] = {}
    for row in settlement_rows:
        if not isinstance(row, SettledMarketOutcome):
            raise TypeError("settlements must contain SettledMarketOutcome records")
        if row.settlement_type != "win_loss":
            raise ValueError("only standard win_loss settlement is supported in v1")
        for field in ("settlement_source", "settlement_record_id", "winning_selection"):
            value = getattr(row, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        quoted_at = _aware(row.quoted_at_utc, "quoted_at_utc")
        settled_at = _aware(row.settled_at_utc, "settled_at_utc")
        if settled_at < quoted_at:
            raise ValueError("settled_at_utc cannot precede quoted_at_utc")
        key = _snapshot_key(
            row.match_id, row.quote_source, row.bookmaker, row.market,
            row.period, row.line, row.quote_phase, quoted_at,
        )
        if key in settlements_by_key:
            raise ValueError(f"duplicate settled market snapshot: {key}")
        settlements_by_key[key] = row

    output: list[MarketEvaluationRow] = []
    seen_links: set[tuple[object, ...]] = set()
    scoring_groups: dict[tuple[object, ...], dict[str, list]] = {}
    matched_links = 0
    missing_probability = 0
    missing_settlement = 0
    missing_both = 0
    for link in link_rows:
        forecast_at = _aware(link.forecast_generated_at_utc, "forecast_generated_at_utc")
        link_retrieved_at = _aware(link.retrieved_at_utc, "link retrieved_at_utc")
        if link_retrieved_at > forecast_at:
            raise ValueError("linked quote snapshot was retrieved after forecast generation")
        key = (
            link.match_id, link.forecast_source_record_id, link.quote_source,
            link.bookmaker, link.market, link.period, link.line, link.quote_phase,
            _aware(link.quoted_at_utc, "link quoted_at_utc"),
        )
        if key in seen_links:
            raise ValueError(f"duplicate forecast/quote link: {key}")
        seen_links.add(key)
        forecast = forecasts_by_key.get(key)
        settlement_key = _snapshot_key(
            link.match_id, link.quote_source, link.bookmaker, link.market,
            link.period, link.line, link.quote_phase, link.quoted_at_utc,
        )
        settlement = settlements_by_key.get(settlement_key)
        if forecast is None and settlement is None:
            missing_both += 1
            continue
        if forecast is None:
            missing_probability += 1
            continue
        if settlement is None:
            missing_settlement += 1
            continue
        if _aware(settlement.settled_at_utc, "settled_at_utc") < forecast_at:
            raise ValueError("settlement cannot precede forecast generation")

        quotes = {quote.selection: quote for quote in link.quotes}
        if len(quotes) != len(link.quotes):
            raise ValueError("linked quote snapshot contains duplicate selections")
        for quote in link.quotes:
            quote_key = _snapshot_key(
                quote.match_id, quote.source, quote.bookmaker, quote.market,
                quote.period, quote.line, quote.quote_phase, quote.quoted_at_utc,
            )
            if quote_key != settlement_key:
                raise ValueError("linked quote does not match the declared snapshot identity")
            if _aware(quote.retrieved_at_utc, "quote retrieved_at_utc") > forecast_at:
                raise ValueError("quote was retrieved after forecast generation")
        probabilities = dict(forecast.probabilities)
        if set(quotes) != set(probabilities):
            raise ValueError("quote selections and model probability selections must match exactly")
        if settlement.winning_selection not in quotes:
            raise ValueError("winning_selection is not present in the linked quote snapshot")
        matched_links += 1
        # Correct-score books can expose different explicit selections per fixture.
        # Never combine probability rows with different class universes.
        selection_contract = tuple(sorted(quotes))
        score_key = (link.quote_source, link.bookmaker, link.market, link.period, link.line, link.quote_phase, selection_contract)
        score_group = scoring_groups.setdefault(score_key, {"labels": list(selection_contract), "outcomes": [], "probabilities": []})
        score_group["outcomes"].append(settlement.winning_selection)
        score_group["probabilities"].append(probabilities)
        for selection in sorted(quotes):
            quote: MarketQuote = quotes[selection]
            probability = probabilities[selection]
            raw_implied = 1.0 / float(quote.decimal_odds)
            # Proportional de-vig is reported as a baseline only.
            raw_total = sum(1.0 / float(item.decimal_odds) for item in quotes.values())
            fair_probability = raw_implied / raw_total
            won = selection == settlement.winning_selection
            output.append(MarketEvaluationRow(
                match_id=link.match_id,
                forecast_source_record_id=link.forecast_source_record_id,
                quote_source=link.quote_source,
                bookmaker=link.bookmaker,
                market=link.market,
                period=link.period,
                line=link.line,
                quote_phase=link.quote_phase,
                quoted_at_utc=_aware(link.quoted_at_utc, "quoted_at_utc"),
                settled_at_utc=_aware(settlement.settled_at_utc, "settled_at_utc"),
                settlement_source=settlement.settlement_source,
                settlement_record_id=settlement.settlement_record_id,
                selection=selection,
                model_probability=probability,
                bookmaker_fair_probability=fair_probability,
                probability_edge=probability - fair_probability,
                decimal_odds=quote.decimal_odds,
                expected_net_return_per_unit=probability * float(quote.decimal_odds) - 1.0,
                won=won,
                realized_net_return_per_unit=quote.decimal_odds - Decimal(1) if won else Decimal(-1),
            ))

    snapshot_count = len(link_rows)
    matched_ids = sorted({row.match_id for row in output})
    market_metrics = []
    for score_key, group in sorted(scoring_groups.items(), key=lambda item: tuple(str(x) for x in item[0])):
        market_metrics.append({
            "identity": {
                "quote_source": score_key[0], "bookmaker": score_key[1],
                "market": score_key[2], "period": score_key[3],
                "line": str(score_key[4]) if score_key[4] is not None else None,
                "quote_phase": score_key[5], "selection_contract": list(score_key[6]),
            },
            **multiclass_probability_metrics(
                group["outcomes"], group["probabilities"], labels=group["labels"]
            ),
        })
    return {
        "rows": tuple(output),
        "market_probability_metrics": tuple(market_metrics),
        "coverage": {
            "linked_quote_snapshots": snapshot_count,
            "matched_settled_snapshots": matched_links,
            "missing_model_probability_snapshots": missing_probability,
            "missing_settlement_snapshots": missing_settlement,
            "missing_both_snapshots": missing_both,
            "unmatched_snapshots": snapshot_count - matched_links - missing_probability - missing_settlement - missing_both,
            "selection_rows": len(output),
            "matched_fixtures": len(matched_ids),
            "fixture_ids": matched_ids,
        },
        "scope": {
            "settlement": "standard_win_loss_only",
            "de_vig": "proportional_overround_normalization_baseline",
            "return_unit": "one unit staked on each selection independently",
            "portfolio_profitability_claim": False,
        },
    }
