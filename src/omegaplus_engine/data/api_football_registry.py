"""Explicit API-Football catalogue to canonical global registry adapter.

Provider catalogue fields do not reliably establish gender, age group or
international scope. Those dimensions are required inputs, never guessed.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from omegaplus_engine.data.competition_catalog import Competition
from omegaplus_engine.data.competition_seasons import CompetitionSeason
from omegaplus_engine.data.global_competition_registry import (
    CompetitionCoverageEvidence,
    CompetitionIdentity,
    ProviderCompetitionReference,
)


def _slug(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")
    if not normalized:
        raise ValueError("canonical competition identity components must contain letters or digits")
    return normalized


def api_football_competition_to_identity(
    item: Competition,
    *,
    retrieved_at_utc: datetime,
    gender: str,
    age_group: str,
    scope: str,
    region: str | None = None,
) -> CompetitionIdentity:
    """Convert provider catalogue metadata without inventing missing dimensions."""
    if not isinstance(item, Competition):
        raise TypeError("item must be an API-Football Competition")
    if retrieved_at_utc.tzinfo is None or retrieved_at_utc.utcoffset() is None:
        raise ValueError("retrieved_at_utc must be timezone-aware")
    if scope == "domestic":
        if not item.country_code:
            raise ValueError("domestic conversion requires provider country_code")
        territory = item.country_code.casefold()
        country_name = item.country
        canonical_scope = "domestic"
        canonical_region = None
    elif scope == "international":
        if not region or not region.strip():
            raise ValueError("international conversion requires an explicit governing region")
        territory = _slug(region)
        country_name = None
        canonical_scope = "international"
        canonical_region = region.strip()
    else:
        raise ValueError("scope must be explicitly domestic or international")
    reference = ProviderCompetitionReference(
        provider="api-football",
        provider_competition_id=str(item.provider_league_id),
        retrieved_at_utc=retrieved_at_utc.astimezone(timezone.utc),
    )
    competition_id = ":".join((
        "football", territory, _slug(item.competition_type),
        _slug(gender), _slug(age_group), _slug(item.name),
    ))
    return CompetitionIdentity(
        competition_id=competition_id,
        sport_id="football",
        name=item.name,
        competition_type=item.competition_type,
        scope=canonical_scope,
        country_code=item.country_code.upper() if canonical_scope == "domestic" else None,
        country_name=country_name,
        region=canonical_region,
        gender=gender,
        age_group=age_group,
        provider_references=(reference,),
        coverage=CompetitionCoverageEvidence(provider_references=(reference,)),
    )


def api_football_seasons_to_canonical(
    item: Competition,
    identity: CompetitionIdentity,
) -> tuple[CompetitionSeason, ...]:
    """Convert observed provider season years; do not infer season date ranges."""
    if identity.sport_id != "football":
        raise ValueError("API-Football competition seasons must be football-scoped")
    if not any(
        ref.provider == "api-football"
        and ref.provider_competition_id == str(item.provider_league_id)
        for ref in identity.provider_references
    ):
        raise ValueError("competition identity does not contain this provider reference")
    return tuple(
        CompetitionSeason(
            sport_id="football",
            competition_id=identity.competition_id,
            season_id=str(year),
            label=str(year),
            status="in_progress" if year == item.current_season else "unknown",
            source_reference=f"api-football:league:{item.provider_league_id}:season:{year}",
        )
        for year in item.seasons
    )
