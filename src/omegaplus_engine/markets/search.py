"""Fixture-first all-market search orchestration over verified snapshots.

Provider acquisition remains outside this pure service. Callers must supply the
complete observed source batch for the run and must not imply wider coverage
than the provider/source inventory actually establishes.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Mapping

from .opportunity import (
    FixtureSnapshot,
    MarketOfferSnapshot,
    OpportunityEvaluation,
    OpportunityPolicy,
    SelectionForecast,
    evaluate_opportunity,
    rank_opportunities,
)


@dataclass(frozen=True, slots=True)
class FixtureOpportunitySummary:
    fixture_id: str
    offers_discovered: int
    offers_scored: int
    offers_unscored: int
    eligible_opportunities: int
    best_probability_offer_id: str | None
    best_value_offer_id: str | None
    best_evidence_offer_id: str | None


@dataclass(frozen=True, slots=True)
class FixtureFirstSearchResult:
    as_of_utc: datetime
    fixture_count: int
    offers_received: int
    offers_scored: int
    offers_unscored: int
    eligible_count: int
    rejected_count: int
    market_family_counts: Mapping[str, int]
    evaluations: tuple[OpportunityEvaluation, ...]
    rankings: Mapping[str, tuple[OpportunityEvaluation, ...]]
    fixtures: tuple[FixtureOpportunitySummary, ...]


def run_fixture_first_search(
    fixtures: Iterable[FixtureSnapshot],
    offers: Iterable[MarketOfferSnapshot],
    forecasts: Iterable[SelectionForecast],
    *,
    as_of_utc: datetime,
    evidence_quality_by_fixture: Mapping[str, float],
    policy: OpportunityPolicy = OpportunityPolicy(),
) -> FixtureFirstSearchResult:
    """Join actual fixture offers to exact forecast contracts and rank all markets.

    No market family is preferred or hardcoded. An offer is scored only when
    there is exactly one forecast for the same fixture, market, selection and
    exact numeric line. Unmatched offers remain visible in unscored counts.
    """
    fixture_rows = tuple(fixtures)
    offer_rows = tuple(offers)
    forecast_rows = tuple(forecasts)
    fixture_by_id = {row.fixture_id: row for row in fixture_rows}
    if len(fixture_by_id) != len(fixture_rows):
        raise ValueError("fixture snapshot IDs must be unique within a search run")
    if len({row.offer_id for row in offer_rows}) != len(offer_rows):
        raise ValueError("offer IDs must be unique within a search run")

    forecasts_by_key: dict[tuple[str, str, str, object], list[SelectionForecast]] = defaultdict(list)
    for forecast in forecast_rows:
        forecasts_by_key[
            (forecast.fixture_id, forecast.market_id, forecast.selection, forecast.line)
        ].append(forecast)

    evaluations: list[OpportunityEvaluation] = []
    scored_by_fixture: Counter[str] = Counter()
    offers_by_fixture: Counter[str] = Counter()
    family_counts: Counter[str] = Counter()
    unscored = 0

    for offer in offer_rows:
        family_counts[offer.market_family] += 1
        offers_by_fixture[offer.fixture_id] += 1
        fixture = fixture_by_id.get(offer.fixture_id)
        if fixture is None:
            unscored += 1
            continue
        key = (offer.fixture_id, offer.market_id, offer.selection, offer.line)
        matches = forecasts_by_key.get(key, [])
        if len(matches) != 1:
            unscored += 1
            continue
        quality = evidence_quality_by_fixture.get(offer.fixture_id)
        if quality is None:
            unscored += 1
            continue
        evaluations.append(evaluate_opportunity(
            fixture, offer, matches[0], as_of_utc=as_of_utc,
            evidence_quality=quality, policy=policy,
        ))
        scored_by_fixture[offer.fixture_id] += 1

    rankings = rank_opportunities(evaluations)
    by_fixture: dict[str, list[OpportunityEvaluation]] = defaultdict(list)
    for evaluation in evaluations:
        by_fixture[evaluation.fixture_id].append(evaluation)

    summaries: list[FixtureOpportunitySummary] = []
    for fixture in sorted(fixture_rows, key=lambda row: (row.kickoff_utc, row.fixture_id)):
        rows = by_fixture.get(fixture.fixture_id, [])
        local = rank_opportunities(rows)
        summaries.append(FixtureOpportunitySummary(
            fixture_id=fixture.fixture_id,
            offers_discovered=offers_by_fixture[fixture.fixture_id],
            offers_scored=scored_by_fixture[fixture.fixture_id],
            offers_unscored=offers_by_fixture[fixture.fixture_id] - scored_by_fixture[fixture.fixture_id],
            eligible_opportunities=sum(1 for row in rows if row.eligible),
            best_probability_offer_id=(
                local["by_probability"][0].offer_id if local["by_probability"] else None
            ),
            best_value_offer_id=local["by_value"][0].offer_id if local["by_value"] else None,
            best_evidence_offer_id=(
                local["by_evidence_quality"][0].offer_id if local["by_evidence_quality"] else None
            ),
        ))

    return FixtureFirstSearchResult(
        as_of_utc=as_of_utc, fixture_count=len(fixture_rows), offers_received=len(offer_rows),
        offers_scored=len(evaluations), offers_unscored=unscored,
        eligible_count=len(rankings["by_probability"]), rejected_count=len(rankings["rejected"]),
        market_family_counts=dict(sorted(family_counts.items())),
        evaluations=tuple(evaluations), rankings=rankings, fixtures=tuple(summaries),
    )
