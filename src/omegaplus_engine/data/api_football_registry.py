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


def ingest_api_football_catalogue(
    items: tuple[Competition, ...] | list[Competition],
    *,
    store,
    retrieved_at_utc: datetime,
    classifications_by_provider_id: dict[int, dict[str, str]],
) -> dict[str, object]:
    """Persist a discovered catalogue using explicit competition classifications.

    All catalogue rows are converted and validated before the first write. The
    caller must classify gender, age group and scope for every provider ID;
    missing classifications are not inferred from names or country metadata.
    """
    from omegaplus_engine.data.competition_registry_store import CompetitionRegistryStore

    if not isinstance(store, CompetitionRegistryStore):
        raise TypeError("store must be a CompetitionRegistryStore")
    if not isinstance(items, (tuple, list)):
        raise TypeError("items must be a list or tuple of Competition records")
    provider_ids = [item.provider_league_id for item in items]
    if len(provider_ids) != len(set(provider_ids)):
        raise ValueError("catalogue contains duplicate provider competition IDs")

    prepared = []
    for item in items:
        classification = classifications_by_provider_id.get(item.provider_league_id)
        if not isinstance(classification, dict):
            raise ValueError(
                f"explicit classification missing for provider competition {item.provider_league_id}"
            )
        required = {"gender", "age_group", "scope"}
        if not required.issubset(classification):
            raise ValueError(
                f"classification for provider competition {item.provider_league_id} "
                "must include gender, age_group and scope"
            )
        identity = api_football_competition_to_identity(
            item,
            retrieved_at_utc=retrieved_at_utc,
            gender=classification["gender"],
            age_group=classification["age_group"],
            scope=classification["scope"],
            region=classification.get("region"),
        )
        seasons = api_football_seasons_to_canonical(item, identity)
        prepared.append((identity, seasons))

    registered = existing = season_count = 0
    for identity, seasons in prepared:
        result = store.register(identity)
        if result["status"] == "registered":
            registered += 1
        else:
            existing += 1
        for season in seasons:
            store.add_season(season)
            season_count += 1

    return {
        "catalogue_entries_received": len(items),
        "competitions_registered": registered,
        "competitions_already_present": existing,
        "season_records_processed": season_count,
        "coverage_level": "discovered",
        "provider": "api-football",
        "prediction_readiness": "not_established",
    }
