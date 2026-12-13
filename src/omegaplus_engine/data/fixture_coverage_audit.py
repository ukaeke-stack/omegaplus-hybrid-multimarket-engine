"""Expected-vs-observed fixture and market coverage audits.

This module consumes an independently reviewed fixture inventory and explicit
provider observations. It never infers expected fixtures from the observed
dataset and never treats missing records as zero-valued outcomes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True, slots=True)
class ExpectedCompetitionSeason:
    """Reviewed inventory of expected canonical fixture IDs for one season."""
    competition_id: str
    season_id: str
    fixture_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.competition_id.strip() or not self.season_id.strip():
            raise ValueError("competition_id and season_id are required")
        if not self.fixture_ids:
            raise ValueError("fixture_ids must contain at least one reviewed fixture")
        if any(not item.strip() for item in self.fixture_ids):
            raise ValueError("fixture_ids cannot contain blank values")
        if len(set(self.fixture_ids)) != len(self.fixture_ids):
            raise ValueError("fixture_ids must be unique")


@dataclass(frozen=True, slots=True)
class FixtureMarketObservation:
    """One provider observation; flags mean the data is actually present."""
    source_id: str
    competition_id: str
    season_id: str
    provider_fixture_id: str
    canonical_fixture_id: str | None
    has_final_result: bool
    available_markets: frozenset[str] = frozenset()
    identity_resolved: bool = True
    conflict_flag: bool = False

    def __post_init__(self) -> None:
        required = (self.source_id, self.competition_id, self.season_id, self.provider_fixture_id)
        if any(not value.strip() for value in required):
            raise ValueError("source, competition, season and provider fixture IDs are required")
        if self.canonical_fixture_id is not None and not self.canonical_fixture_id.strip():
            raise ValueError("canonical_fixture_id must be non-blank or None")
        if self.identity_resolved and self.canonical_fixture_id is None:
            raise ValueError("resolved identity requires canonical_fixture_id")
        if not self.identity_resolved and self.canonical_fixture_id is not None:
            raise ValueError("unresolved identity must not claim a canonical_fixture_id")
        if any(not market.strip() for market in self.available_markets):
            raise ValueError("market names cannot be blank")


@dataclass(frozen=True, slots=True)
class MarketCoverage:
    market: str
    fixtures_with_data: int
    fixtures_missing_data: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CompetitionSeasonCoverageAudit:
    competition_id: str
    season_id: str
    expected_fixtures: int
    observed_fixtures: int
    missing_fixture_ids: tuple[str, ...]
    unexpected_fixture_ids: tuple[str, ...]
    fixtures_with_final_result: int
    fixtures_missing_final_result: tuple[str, ...]
    market_coverage: tuple[MarketCoverage, ...]
    unresolved_identity_rows: int
    conflict_fixture_ids: tuple[str, ...]


def audit_fixture_market_coverage(
    expectations: Iterable[ExpectedCompetitionSeason],
    observations: Iterable[FixtureMarketObservation],
    *,
    required_markets: Iterable[str],
) -> tuple[CompetitionSeasonCoverageAudit, ...]:
    """Compare provider observations with an independent reviewed inventory.

    A fixture counts as observed only when at least one provider row maps it to
    a canonical fixture ID. Market availability is unioned across providers.
    Conflicts and unresolved identities remain visible; no source is preferred.
    """
    expected_rows = tuple(expectations)
    observed_rows = tuple(observations)
    markets = tuple(sorted(set(required_markets)))
    if not markets or any(not item.strip() for item in markets):
        raise ValueError("required_markets must contain non-blank market names")

    expected_by_key: dict[tuple[str, str], ExpectedCompetitionSeason] = {}
    for item in expected_rows:
        key = (item.competition_id, item.season_id)
        if key in expected_by_key:
            raise ValueError(f"duplicate expected competition-season inventory: {key}")
        expected_by_key[key] = item

    observed_by_key: dict[tuple[str, str], list[FixtureMarketObservation]] = {}
    seen_source_fixture: set[tuple[str, str, str, str]] = set()
    for item in observed_rows:
        key = (item.competition_id, item.season_id)
        if key not in expected_by_key:
            raise ValueError(f"observation has no reviewed inventory: {key}")
        source_key = (item.source_id, item.competition_id, item.season_id, item.provider_fixture_id)
        if source_key in seen_source_fixture:
            raise ValueError(f"duplicate provider fixture observation: {source_key}")
        seen_source_fixture.add(source_key)
        observed_by_key.setdefault(key, []).append(item)

    reports = []
    for key, inventory in sorted(expected_by_key.items()):
        rows = observed_by_key.get(key, [])
        by_fixture: dict[str, list[FixtureMarketObservation]] = {}
        unresolved = 0
        for row in rows:
            if not row.identity_resolved:
                unresolved += 1
                continue
            assert row.canonical_fixture_id is not None
            by_fixture.setdefault(row.canonical_fixture_id, []).append(row)

        expected_ids = set(inventory.fixture_ids)
        observed_ids = set(by_fixture)
        missing = tuple(sorted(expected_ids - observed_ids))
        unexpected = tuple(sorted(observed_ids - expected_ids))
        with_result = {
            fixture_id for fixture_id, fixture_rows in by_fixture.items()
            if any(row.has_final_result for row in fixture_rows)
        }
        market_reports = []
        for market in markets:
            present = {
                fixture_id for fixture_id, fixture_rows in by_fixture.items()
                if any(market in row.available_markets for row in fixture_rows)
            }
            market_reports.append(MarketCoverage(
                market=market,
                fixtures_with_data=len(present & expected_ids),
                fixtures_missing_data=tuple(sorted(expected_ids - present)),
            ))
        conflicts = tuple(sorted(
            fixture_id for fixture_id, fixture_rows in by_fixture.items()
            if any(row.conflict_flag for row in fixture_rows)
        ))
        reports.append(CompetitionSeasonCoverageAudit(
            competition_id=key[0], season_id=key[1],
            expected_fixtures=len(expected_ids),
            observed_fixtures=len(observed_ids & expected_ids),
            missing_fixture_ids=missing,
            unexpected_fixture_ids=tuple(sorted(unexpected)),
            fixtures_with_final_result=len(with_result & expected_ids),
            fixtures_missing_final_result=tuple(sorted(expected_ids - with_result)),
            market_coverage=tuple(market_reports),
            unresolved_identity_rows=unresolved,
            conflict_fixture_ids=conflicts,
        ))
    return tuple(reports)