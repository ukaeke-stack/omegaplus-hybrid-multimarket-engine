from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.api_football_registry import (
    api_football_competition_to_identity,
    api_football_seasons_to_canonical,
)
from omegaplus_engine.data.competition_catalog import Competition, CompetitionSeasonCoverage
from omegaplus_engine.data.competition_registry_store import CompetitionRegistryStore


NOW = datetime(2026, 12, 23, 13, tzinfo=timezone.utc)


def sample(country_code="NG"):
    return Competition(
        provider_league_id=999, name="Premier League", competition_type="League",
        country="Nigeria", country_code=country_code, seasons=(2024, 2025),
        current_season=2025,
        season_coverage=(CompetitionSeasonCoverage(2025, True, True, False),),
    )


def test_adapter_requires_explicit_gender_age_and_scope():
    with pytest.raises(TypeError):
        api_football_competition_to_identity(sample(), retrieved_at_utc=NOW)


def test_adapter_maps_domestic_competition_without_claiming_data_readiness():
    identity = api_football_competition_to_identity(
        sample(), retrieved_at_utc=NOW, gender="men", age_group="senior",
        scope="domestic",
    )
    assert identity.country_code == "NG"
    assert identity.gender == "men"
    assert identity.age_group == "senior"
    assert identity.coverage_level == "discovered"
    assert identity.coverage.validated_market_ids == ()


def test_adapter_requires_region_for_international_competitions():
    with pytest.raises(ValueError, match="governing region"):
        api_football_competition_to_identity(
            sample(None), retrieved_at_utc=NOW, gender="men",
            age_group="senior", scope="international",
        )
    identity = api_football_competition_to_identity(
        sample(None), retrieved_at_utc=NOW, gender="men",
        age_group="senior", scope="international", region="Africa",
    )
    assert identity.scope == "international"
    assert identity.country_code is None
    assert identity.region == "Africa"


def test_provider_competition_adapter_and_season_store_round_trip():
    provider = sample()
    identity = api_football_competition_to_identity(
        provider, retrieved_at_utc=NOW, gender="women",
        age_group="senior", scope="domestic",
    )
    seasons = api_football_seasons_to_canonical(provider, identity)
    assert [season.season_id for season in seasons] == ["2024", "2025"]
    assert seasons[1].status == "in_progress"
    assert seasons[1].start_date is None
    store = CompetitionRegistryStore()
    store.register(identity)
    for season in seasons:
        store.add_season(season)
    assert [row["season_id"] for row in store.list_seasons("football", identity.competition_id)] == [
        "2024", "2025"
    ]


def test_adapter_rejects_naive_retrieval_timestamp():
    with pytest.raises(ValueError, match="timezone-aware"):
        api_football_competition_to_identity(
            sample(), retrieved_at_utc=datetime(2026, 12, 23),
            gender="men", age_group="senior", scope="domestic",
        )


def test_adapter_keeps_distinct_gender_age_competitions_separate():
    men's = api_football_competition_to_identity(
        sample(), retrieved_at_utc=NOW, gender="men", age_group="senior",
        scope="domestic",
    )
    women's = api_football_competition_to_identity(
        sample(), retrieved_at_utc=NOW, gender="women", age_group="senior",
        scope="domestic",
    )
    youth = api_football_competition_to_identity(
        sample(), retrieved_at_utc=NOW, gender="men", age_group="youth",
        scope="domestic",
    )
    assert len({men's.competition_id, women's.competition_id, youth.competition_id}) == 3
