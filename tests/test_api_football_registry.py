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
    mens = api_football_competition_to_identity(
        sample(), retrieved_at_utc=NOW, gender="men", age_group="senior",
        scope="domestic",
    )
    womens = api_football_competition_to_identity(
        sample(), retrieved_at_utc=NOW, gender="women", age_group="senior",
        scope="domestic",
    )
    youth = api_football_competition_to_identity(
        sample(), retrieved_at_utc=NOW, gender="men", age_group="youth",
        scope="domestic",
    )
    assert len({mens.competition_id, womens.competition_id, youth.competition_id}) == 3


def test_catalogue_ingestion_persists_only_explicitly_classified_competitions():
    from omegaplus_engine.data.api_football_registry import ingest_api_football_catalogue

    first = sample()
    second = Competition(
        provider_league_id=1000, name="National Cup", competition_type="Cup",
        country="Nigeria", country_code="NG", seasons=(2025,), current_season=2025,
    )
    store = CompetitionRegistryStore()
    classifications = {
        999: {"gender": "men", "age_group": "senior", "scope": "domestic"},
        1000: {"gender": "women", "age_group": "senior", "scope": "domestic"},
    }
    result = ingest_api_football_catalogue(
        [first, second], store=store, retrieved_at_utc=NOW,
        classifications_by_provider_id=classifications,
    )
    assert result["competitions_registered"] == 2
    assert result["season_records_processed"] == 3
    assert result["prediction_readiness"] == "not_established"
    assert len(store.list_competitions(sport_id="football")) == 2
    assert len(store.list_seasons("football", "football:ng:league:men:senior:premier-league")) == 2
    # Replaying the same provider catalogue is idempotent.
    replay = ingest_api_football_catalogue(
        [first, second], store=store, retrieved_at_utc=NOW,
        classifications_by_provider_id=classifications,
    )
    assert replay["competitions_already_present"] == 2
    store.close()


def test_catalogue_ingestion_prevalidates_all_classifications_before_writing():
    from omegaplus_engine.data.api_football_registry import ingest_api_football_catalogue

    store = CompetitionRegistryStore()
    with pytest.raises(ValueError, match="classification missing"):
        ingest_api_football_catalogue(
            [sample(), Competition(
                provider_league_id=1000, name="National Cup", competition_type="Cup",
                country="Nigeria", country_code="NG", seasons=(2025,), current_season=2025,
            )],
            store=store,
            retrieved_at_utc=NOW,
            classifications_by_provider_id={
                999: {"gender": "men", "age_group": "senior", "scope": "domestic"},
            },
        )
    assert store.list_competitions() == []
    store.close()



def test_catalogue_ingestion_rolls_back_entire_batch_on_late_crosswalk_conflict():
    from omegaplus_engine.data.api_football_registry import ingest_api_football_catalogue

    store = CompetitionRegistryStore()
    existing = api_football_competition_to_identity(
        sample(), retrieved_at_utc=NOW, gender="men", age_group="senior",
        scope="domestic",
    )
    store.register(existing)

    new_competition = Competition(
        provider_league_id=1001, name="New Cup", competition_type="Cup",
        country="Nigeria", country_code="NG", seasons=(2025,), current_season=2025,
    )
    conflicting_competition = Competition(
        provider_league_id=999, name="Renamed Premier League", competition_type="League",
        country="Nigeria", country_code="NG", seasons=(2025,), current_season=2025,
    )
    classifications = {
        1001: {"gender": "men", "age_group": "senior", "scope": "domestic"},
        999: {"gender": "men", "age_group": "senior", "scope": "domestic"},
    }
    with pytest.raises(ValueError, match="already maps to another canonical"):
        ingest_api_football_catalogue(
            [new_competition, conflicting_competition],
            store=store,
            retrieved_at_utc=NOW,
            classifications_by_provider_id=classifications,
        )

    # The first record must not leak into storage when a later row fails.
    assert len(store.list_competitions(sport_id="football")) == 1
    assert store.get_by_provider("football", "api-football", "1001") is None
    store.close()


def test_catalogue_ingestion_reports_new_and_existing_seasons_on_replay():
    from omegaplus_engine.data.api_football_registry import ingest_api_football_catalogue

    store = CompetitionRegistryStore()
    provider = sample()
    classifications = {
        999: {"gender": "men", "age_group": "senior", "scope": "domestic"},
    }
    first = ingest_api_football_catalogue(
        [provider], store=store, retrieved_at_utc=NOW,
        classifications_by_provider_id=classifications,
    )
    replay = ingest_api_football_catalogue(
        [provider], store=store, retrieved_at_utc=NOW,
        classifications_by_provider_id=classifications,
    )
    assert first["season_records_processed"] == 2
    assert replay["season_records_processed"] == 2
    assert replay["competitions_registered"] == 0
    assert replay["competitions_already_present"] == 1
    store.close()
