"""Fixture and market-catalogue response contracts.

These builders serialize verified domain inputs. They do not fetch fixtures or
decide source reconciliation; callers must supply those decisions explicitly.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable

from omegaplus_engine.markets.catalog import get_market, list_markets


def _iso_utc(value: datetime, field: str) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class FixtureSnapshot:
    match_id: str
    competition_id: str
    competition_name: str
    country: str
    season: str
    kickoff_utc: datetime
    home_team_id: str
    home_team_name: str
    away_team_id: str
    away_team_name: str
    status: str
    verification: str
    retrieved_at_utc: datetime
    stale: bool

    def __post_init__(self) -> None:
        required = (
            ("match_id", self.match_id),
            ("competition_id", self.competition_id),
            ("competition_name", self.competition_name),
            ("country", self.country),
            ("season", self.season),
            ("home_team_id", self.home_team_id),
            ("home_team_name", self.home_team_name),
            ("away_team_id", self.away_team_id),
            ("away_team_name", self.away_team_name),
        )
        for field, value in required:
            if not value.strip():
                raise ValueError(f"{field} must be non-empty")
        if self.home_team_id == self.away_team_id:
            raise ValueError("home and away team IDs must differ")
        if self.home_team_name.casefold() == self.away_team_name.casefold():
            raise ValueError("home and away team names must differ")
        if self.status not in {
            "scheduled", "live", "completed", "postponed", "cancelled",
            "abandoned", "unknown",
        }:
            raise ValueError("unsupported fixture status")
        if self.verification not in {"verified", "unverified", "conflicted"}:
            raise ValueError("unsupported fixture verification state")
        _iso_utc(self.kickoff_utc, "kickoff_utc")
        _iso_utc(self.retrieved_at_utc, "retrieved_at_utc")
        if not isinstance(self.stale, bool):
            raise ValueError("stale must be an explicit boolean")


def fixture_response(fixture: FixtureSnapshot) -> dict[str, Any]:
    """Serialize one fixture without inferring eligibility from missing data."""
    return {
        "match_id": fixture.match_id,
        "competition": {
            "id": fixture.competition_id,
            "name": fixture.competition_name,
            "country": fixture.country,
        },
        "season": fixture.season,
        "kickoff_utc": _iso_utc(fixture.kickoff_utc, "kickoff_utc"),
        "home_team": {"id": fixture.home_team_id, "name": fixture.home_team_name},
        "away_team": {"id": fixture.away_team_id, "name": fixture.away_team_name},
        "status": fixture.status,
        "verification": fixture.verification,
        "source_freshness": {
            "retrieved_at_utc": _iso_utc(fixture.retrieved_at_utc, "retrieved_at_utc"),
            "stale": fixture.stale,
        },
    }


def market_catalog_response() -> dict[str, list[dict[str, Any]]]:
    """Serialize the canonical market catalogue, preserving lifecycle gates."""
    entries = []
    for market in list_markets():
        if market.status == "planned":
            readiness = "planned"
            availability = "unavailable"
        else:
            readiness = "research_only"
            availability = "research_opt_in_required"
        entries.append({
            "market_id": market.market_id,
            "label": market.label,
            "family": market.family,
            "outcomes": list(market.outcomes),
            "probability_kind": market.probability_kind,
            "readiness": readiness,
            "settlement_basis": market.settlement_basis,
            "availability": availability,
        })
    return {"data": entries}


def market_availability_response(
    market_ids: Iterable[str],
    *,
    fixture: FixtureSnapshot,
    supported_market_ids: Iterable[str],
    research_opt_in: bool,
) -> dict[str, list[dict[str, str]]]:
    """Resolve availability only when fixture state and all market gates permit it."""
    requested_ids = list(market_ids)
    if len(requested_ids) != len(set(requested_ids)):
        raise ValueError("market_ids must not contain duplicates")
    if not isinstance(research_opt_in, bool):
        raise ValueError("research_opt_in must be an explicit boolean")

    supported_ids = list(supported_market_ids)
    if len(supported_ids) != len(set(supported_ids)):
        raise ValueError("supported_market_ids must not contain duplicates")
    # Treat stale or misspelled model registrations as configuration errors;
    # they must not silently influence the availability result.
    for supported_id in supported_ids:
        get_market(supported_id)
    supported = set(supported_ids)
    if fixture.stale:
        fixture_block_reason = "STALE_FIXTURE_DATA"
    elif fixture.verification != "verified":
        fixture_block_reason = "FIXTURE_NOT_VERIFIED"
    elif fixture.status != "scheduled":
        fixture_block_reason = "FIXTURE_NOT_PREMATCH"
    else:
        fixture_block_reason = None

    results = []
    for market_id in requested_ids:
        market = get_market(market_id)
        if market.status == "planned":
            availability = "unavailable"
            reason = "MARKET_PLANNED"
        elif fixture_block_reason is not None:
            availability = "unavailable"
            reason = fixture_block_reason
        elif market_id not in supported:
            availability = "unavailable"
            reason = "NO_SPECIALIST_MODEL"
        elif not research_opt_in:
            availability = "research_opt_in_required"
            reason = "RESEARCH_OPT_IN_REQUIRED"
        else:
            availability = "available"
            reason = "RESEARCH_ONLY"
        results.append({
            "market_id": market.market_id,
            "readiness": "planned" if market.status == "planned" else "research_only",
            "availability": availability,
            "reason": reason,
        })
    return {"data": results}
