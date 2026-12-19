"""Discover competition coverage from the authenticated API-Football catalogue.

This module reports only competitions returned by the provider for the supplied
filters. It does not assume that NPFL, CAF, or any other competition is included
in a particular subscription.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from omegaplus_engine.data.api_football import ApiFootballClient, ApiFootballError


@dataclass(frozen=True, slots=True)
class CompetitionSeasonCoverage:
    season: int
    fixture_statistics: bool | None
    fixture_events: bool | None
    odds: bool | None


@dataclass(frozen=True, slots=True)
class Competition:
    provider_league_id: int
    name: str
    competition_type: str
    country: str
    country_code: str | None
    seasons: tuple[int, ...]
    current_season: int | None
    season_coverage: tuple[CompetitionSeasonCoverage, ...] = ()


def discover_competitions(
    client: ApiFootballClient,
    *,
    country: str | None = None,
    season: int | None = None,
    max_pages: int = 100,
) -> list[Competition]:
    """Fetch provider-listed competitions, optionally filtered by country/season."""
    if country is not None and (not isinstance(country, str) or not country.strip()):
        raise ValueError("country must be a non-empty string when supplied")
    if season is not None and (
        isinstance(season, bool) or not isinstance(season, int) or season < 1900
    ):
        raise ValueError("season must be a valid four-digit year")
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
        raise ValueError("max_pages must be a positive integer")

    params: dict[str, str | int] = {}
    if country:
        params["country"] = country.strip()
    if season is not None:
        params["season"] = season

    found: list[Competition] = []
    page = 1
    while page <= max_pages:
        payload = client._get_json("leagues", {**params, "page": page})
        rows = payload.get("response")
        if not isinstance(rows, list):
            raise ApiFootballError("API-Football returned an invalid competition list.")
        for row in rows:
            if not isinstance(row, dict):
                raise ApiFootballError("API-Football returned a malformed competition catalogue entry.")
            league = row.get("league")
            country_info = row.get("country") or {}
            seasons_data = row.get("seasons") or []
            if not isinstance(league, dict) or not isinstance(country_info, dict) or not isinstance(seasons_data, list):
                raise ApiFootballError("API-Football returned a malformed competition catalogue entry.")
            league_id = league.get("id")
            name = league.get("name")
            kind = league.get("type")
            country_name = country_info.get("name") or "Unknown"
            country_code = country_info.get("code")
            years = tuple(sorted({
                item["year"] for item in seasons_data
                if isinstance(item, dict)
                and isinstance(item.get("year"), int)
                and not isinstance(item.get("year"), bool)
            }))
            current = next((
                item["year"] for item in seasons_data
                if isinstance(item, dict) and item.get("current") is True
                and isinstance(item.get("year"), int)
                and not isinstance(item.get("year"), bool)
            ), None)
            season_coverage = []
            for item in seasons_data:
                if not isinstance(item, dict) or isinstance(item.get("year"), bool) or not isinstance(item.get("year"), int):
                    continue
                coverage = item.get("coverage")
                if coverage is None:
                    continue
                if not isinstance(coverage, dict):
                    raise ApiFootballError("API-Football returned malformed season coverage metadata.")
                fixtures_coverage = coverage.get("fixtures")
                if fixtures_coverage is not None and not isinstance(fixtures_coverage, dict):
                    raise ApiFootballError("API-Football returned malformed fixture coverage metadata.")
                fixtures_coverage = fixtures_coverage or {}
                stats_flag = fixtures_coverage.get("statistics_fixtures")
                events_flag = fixtures_coverage.get("events")
                odds_flag = coverage.get("odds")
                for flag_name, flag_value in (
                    ("statistics_fixtures", stats_flag),
                    ("events", events_flag),
                    ("odds", odds_flag),
                ):
                    if flag_value is not None and not isinstance(flag_value, bool):
                        raise ApiFootballError(f"API-Football returned invalid {flag_name} coverage flag.")
                season_coverage.append(CompetitionSeasonCoverage(
                    season=item["year"],
                    fixture_statistics=stats_flag,
                    fixture_events=events_flag,
                    odds=odds_flag,
                ))
            if isinstance(league_id, bool) or not isinstance(league_id, int) or league_id <= 0:
                raise ApiFootballError("API-Football returned an invalid competition ID.")
            if not all(isinstance(value, str) and value.strip() for value in (name, kind, country_name)):
                raise ApiFootballError("API-Football returned incomplete competition metadata.")
            found.append(Competition(
                provider_league_id=league_id,
                name=name.strip(),
                competition_type=kind.strip(),
                country=country_name.strip(),
                country_code=country_code if isinstance(country_code, str) else None,
                seasons=years,
                current_season=current,
                season_coverage=tuple(sorted(season_coverage, key=lambda item: item.season)),
            ))

        paging = payload.get("paging") or {}
        if not isinstance(paging, dict):
            raise ApiFootballError("API-Football returned invalid catalogue pagination.")
        raw_total = paging.get("total", page)
        if isinstance(raw_total, bool):
            raise ApiFootballError("API-Football returned invalid catalogue pagination.")
        try:
            total = int(raw_total)
        except (TypeError, ValueError) as exc:
            raise ApiFootballError("API-Football returned invalid catalogue pagination.") from exc
        if total < 1 or total < page or str(total) != str(raw_total):
            raise ApiFootballError("API-Football catalogue pagination is inconsistent.")
        if page >= total:
            return found
        page += 1

    raise ApiFootballError(
        f"Competition discovery exceeded the configured {max_pages}-page safety limit."
    )


def coverage_report(
    competitions: list[Competition],
    *,
    target_countries: tuple[str, ...] = ("Nigeria",),
    target_terms: tuple[str, ...] = ("CAF", "Champions League", "Confederation Cup"),
) -> dict[str, Any]:
    """Summarize observed target coverage without claiming subscription completeness."""
    normalized = [item for item in competitions]
    countries = {item.casefold() for item in target_countries}
    terms = tuple(term.casefold() for term in target_terms)
    matches = [
        item for item in normalized
        if item.country.casefold() in countries
        or any(term in item.name.casefold() for term in terms)
    ]
    return {
        "provider_catalogue_entries": len(normalized),
        "target_competitions_observed": [
            {
                "provider_league_id": item.provider_league_id,
                "name": item.name,
                "type": item.competition_type,
                "country": item.country,
                "country_code": item.country_code,
                "seasons": list(item.seasons),
                "current_season": item.current_season,
                "season_coverage": [
                    {
                        "season": coverage.season,
                        "fixture_statistics": coverage.fixture_statistics,
                        "fixture_events": coverage.fixture_events,
                        "odds": coverage.odds,
                    }
                    for coverage in item.season_coverage
                ],
            }
            for item in matches
        ],
        "coverage_status": "observed_in_provider_catalogue" if matches else "not_observed",
        "subscription_entitlement": "not_verified",
        "note": (
            "Catalogue visibility does not prove fixture access, historical depth, "
            "or subscription entitlement. Validate each competition with fixture "
            "requests and the account's plan/quota before production ingestion."
        ),
    }


def audit_historical_season_coverage(
    competitions: list[Competition],
    *,
    required_seasons: tuple[int, ...],
    country: str | None = None,
    name_terms: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Audit observed season years for a caller-defined competition target.

    This function deliberately accepts explicit target criteria rather than
    assuming provider league IDs or subscription access for a competition.
    """
    if not required_seasons:
        raise ValueError("required_seasons must contain at least one season year")
    if any(
        isinstance(year, bool) or not isinstance(year, int) or year < 1900
        for year in required_seasons
    ):
        raise ValueError("required_seasons must contain valid four-digit years")
    if country is not None and (not isinstance(country, str) or not country.strip()):
        raise ValueError("country must be a non-empty string when supplied")
    if any(not isinstance(term, str) or not term.strip() for term in name_terms):
        raise ValueError("name_terms must contain non-empty strings")

    normalized_terms = tuple(term.casefold() for term in name_terms)
    candidates = [
        item for item in competitions
        if (country is None or item.country.casefold() == country.casefold())
        and (
            not normalized_terms
            or any(term in item.name.casefold() for term in normalized_terms)
        )
    ]
    required = sorted(set(required_seasons))
    if len(candidates) == 1:
        observed = set(candidates[0].seasons)
        missing = [year for year in required if year not in observed]
        status = "complete" if not missing else "incomplete"
        selected = [{
            "provider_league_id": candidates[0].provider_league_id,
            "name": candidates[0].name,
            "country": candidates[0].country,
            "observed_seasons": sorted(observed),
            "missing_required_seasons": missing,
            "season_coverage": [
                {
                    "season": coverage.season,
                    "fixture_statistics": coverage.fixture_statistics,
                    "fixture_events": coverage.fixture_events,
                    "odds": coverage.odds,
                }
                for coverage in candidates[0].season_coverage
            ],
        }]
    elif not candidates:
        status = "not_observed"
        selected = []
    else:
        status = "ambiguous"
        selected = [{
            "provider_league_id": item.provider_league_id,
            "name": item.name,
            "country": item.country,
            "observed_seasons": list(item.seasons),
        } for item in candidates]

    return {
        "required_seasons": required,
        "candidate_count": len(candidates),
        "coverage_status": status,
        "matches": selected,
        "subscription_entitlement": "not_verified",
        "note": (
            "This audit measures season metadata returned by the provider catalogue only. "
            "It does not prove fixture availability or historical match-result completeness."
        ),
    }
