from datetime import date, datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.data.competition_seasons import CompetitionSeason
from omegaplus_engine.data.competition_registry_store import CompetitionRegistryStore
from omegaplus_engine.data.global_competition_registry import (
    CompetitionCoverageEvidence,
    CompetitionIdentity,
    ProviderCompetitionReference,
)


NOW = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)


def _competition(*, sport_id="football", competition_id="football:ng:npfl",
                 provider_id="npfl-1", country_code="NG", country_name="Nigeria"):
    refs = (ProviderCompetitionReference("provider-a", provider_id, NOW),) if provider_id else ()
    return CompetitionIdentity(
        competition_id=competition_id, sport_id=sport_id, name="Premier League",
        competition_type="league", scope="domestic", country_code=country_code,
        country_name=country_name, provider_references=refs,
        coverage=CompetitionCoverageEvidence(provider_references=refs),
    )


def test_persistent_competition_and_provider_crosswalk_round_trip(tmp_path):
    db_path = tmp_path / "global.db"
    store = CompetitionRegistryStore(db_path)
    item = _competition()
    assert store.register(item)["status"] == "registered"
    assert store.register(item)["status"] == "existing"
    resolved = store.get_by_provider("football", "provider-a", "npfl-1")
    assert resolved["competition_id"] == "football:ng:npfl"
    assert store.list_competitions(country_code="NG")[0]["competition_id"] == item.competition_id
    store.close()

    reopened = CompetitionRegistryStore(db_path)
    assert reopened.get_by_provider("football", "provider-a", "npfl-1")["sport_id"] == "football"
    reopened.close()


def test_provider_crosswalk_collision_rolls_back_competition_registration():
    store = CompetitionRegistryStore()
    store.register(_competition())
    conflicting = _competition(competition_id="football:ng:other", provider_id="npfl-1")
    with pytest.raises(ValueError, match="already maps"):
        store.register(conflicting)
    assert len(store.list_competitions()) == 1


def test_competition_identity_cannot_be_rewritten_in_place():
    store = CompetitionRegistryStore()
    store.register(_competition())
    changed = CompetitionIdentity(
        competition_id="football:ng:npfl", sport_id="football", name="Renamed League",
        competition_type="league", scope="domestic", country_code="NG",
        country_name="Nigeria",
    )
    with pytest.raises(ValueError, match="different metadata"):
        store.register(changed)


def test_seasons_require_registered_competition_and_are_durable(tmp_path):
    path = tmp_path / "seasons.db"
    store = CompetitionRegistryStore(path)
    season = CompetitionSeason(
        sport_id="football", competition_id="football:ng:npfl",
        season_id="2026", label="2026", start_date=date(2026, 1, 1),
        end_date=date(2026, 12, 31), status="in_progress",
        source_reference="provider-a:season:2026",
    )
    with pytest.raises(KeyError, match="registered"):
        store.add_season(season)
    store.register(_competition())
    assert store.add_season(season)["status"] == "registered"
    assert store.add_season(season)["status"] == "existing"
    store.close()
    reopened = CompetitionRegistryStore(path)
    seasons = reopened.list_seasons("football", "football:ng:npfl")
    assert seasons[0]["season_id"] == "2026"
    assert seasons[0]["status"] == "in_progress"
    reopened.close()


def test_season_identity_rejects_conflicting_metadata_and_invalid_dates():
    store = CompetitionRegistryStore()
    store.register(_competition())
    first = CompetitionSeason("football", "football:ng:npfl", "2026", "2026")
    store.add_season(first)
    with pytest.raises(ValueError, match="different metadata"):
        store.add_season(CompetitionSeason(
            "football", "football:ng:npfl", "2026", "Season 2026"
        ))
    with pytest.raises(ValueError, match="end_date"):
        CompetitionSeason(
            "football", "football:ng:npfl", "2027", "2027",
            start_date=date(2027, 12, 31), end_date=date(2027, 1, 1),
        )


def test_filters_separate_sports_and_competition_demographics():
    store = CompetitionRegistryStore()
    store.register(_competition())
    store.register(_competition(
        sport_id="basketball", competition_id="basketball:ng:league",
        provider_id="league-1",
    ))
    store.register(CompetitionIdentity(
        competition_id="football:ng:women-league", sport_id="football",
        name="Women's League", competition_type="league", scope="domestic",
        country_code="NG", country_name="Nigeria", gender="women",
    ))
    assert len(store.list_competitions(sport_id="football", country_code="NG")) == 2
    assert len(store.list_competitions(sport_id="football", gender="women")) == 1


def test_coverage_report_counts_registry_dimensions_without_claiming_readiness():
    store = CompetitionRegistryStore()
    store.register(_competition())
    store.register(CompetitionIdentity(
        competition_id="football:ng:women-league", sport_id="football",
        name="Women's League", competition_type="league", scope="domestic",
        country_code="NG", country_name="Nigeria", gender="women",
    ))
    report = store.coverage_report(sport_id="football")
    assert report["total_competitions"] == 2
    assert report["by_country"] == {"NG": 2}
    assert report["by_gender"] == {"men": 1, "women": 1}
    assert report["by_coverage_level"] == {"discovered": 1, "registered": 1}
    assert report["interpretation"] == "catalogue_counts_only_not_prediction_readiness"
    assert store.coverage_report(sport_id="basketball")["total_competitions"] == 0



def test_registry_filters_apply_combined_sql_predicates_without_cross_sport_leaks():
    store = CompetitionRegistryStore()
    store.register(_competition())
    store.register(CompetitionIdentity(
        competition_id="football:ng:women-youth", sport_id="football",
        name="Women's Youth League", competition_type="league", scope="domestic",
        country_code="NG", country_name="Nigeria", gender="women", age_group="youth",
    ))
    store.register(_competition(
        sport_id="basketball", competition_id="basketball:ng:league",
        provider_id="basketball-1",
    ))

    selected = store.list_competitions(
        sport_id="football", country_code="NG", gender="men",
        age_group="senior", coverage_level="discovered",
    )
    assert [item["competition_id"] for item in selected] == ["football:ng:npfl"]
    assert store.list_competitions(
        sport_id="football", country_code="NG", gender="women", age_group="youth"
    )[0]["competition_id"] == "football:ng:women-youth"
    assert store.list_competitions(
        sport_id="basketball", country_code="NG"
    )[0]["competition_id"] == "basketball:ng:league"
    store.close()

def test_registry_filter_expression_indexes_are_created():
    store = CompetitionRegistryStore()
    indexes = {
        row["name"] for row in store._db.execute(
            "PRAGMA index_list('global_competitions')"
        ).fetchall()
    }
    assert {
        "idx_global_competitions_country",
        "idx_global_competitions_gender",
        "idx_global_competitions_age_group",
    }.issubset(indexes)
    store.close()

@pytest.mark.parametrize(
    ("field", "value", "index_name"),
    [
        ("country_code", "NG", "idx_global_competitions_country"),
        ("gender", "men", "idx_global_competitions_gender"),
        ("age_group", "senior", "idx_global_competitions_age_group"),
    ],
)
def test_registry_filter_query_plan_uses_expression_index(field, value, index_name):
    store = CompetitionRegistryStore()
    query = (
        "EXPLAIN QUERY PLAN SELECT competition_id FROM global_competitions "
        f"WHERE json_extract(payload_json, '$.{field}')=?"
    )
    plan = " ".join(
        str(row["detail"])
        for row in store._db.execute(query, (value,)).fetchall()
    )
    assert index_name in plan
    store.close()

def test_registry_health_report_confirms_sqlite_capabilities_and_integrity():
    store = CompetitionRegistryStore()
    report = store.health_report()
    assert report["status"] == "healthy"
    assert report["checks"] == {
        "foreign_keys_enabled": True,
        "json_extract_available": True,
        "quick_check_ok": True,
        "required_indexes_present": True,
    }
    assert report["missing_indexes"] == []
    assert report["interpretation"] == (
        "sqlite_store_diagnostics_only_not_production_readiness"
    )
    store.close()


def test_file_backed_registry_health_report_reports_wal_mode(tmp_path):
    store = CompetitionRegistryStore(tmp_path / "health.db")
    report = store.health_report()
    assert report["status"] == "healthy"
    assert report["journal_mode"] == "wal"
    store.close()


def test_read_only_registry_opens_existing_database_without_schema_changes(tmp_path):
    path = tmp_path / "read-only registry #1.sqlite"
    writable = CompetitionRegistryStore(path)
    writable.register(_competition())
    writable.close()

    before = path.read_bytes()
    reader = CompetitionRegistryStore(path, read_only=True)
    assert reader.list_competitions()[0]["competition_id"] == "football:ng:npfl"
    assert reader.count_competitions() == 1
    assert reader.health_report()["status"] == "healthy"
    with pytest.raises(sqlite3.OperationalError):
        reader.register(_competition(competition_id="football:ng:second", provider_id=None))
    with pytest.raises(sqlite3.OperationalError):
        reader.add_season(CompetitionSeason(
            "football", "football:ng:npfl", "2027", "2027"
        ))
    reader.close()
    assert path.read_bytes() == before


def test_read_only_registry_refuses_missing_database_without_creating_it(tmp_path):
    path = tmp_path / "must-not-be-created.sqlite"
    with pytest.raises(FileNotFoundError):
        CompetitionRegistryStore(path, read_only=True)
    assert not path.exists()


def test_read_only_registry_rejects_in_memory_database():
    with pytest.raises(ValueError, match="file-backed"):
        CompetitionRegistryStore(":memory:", read_only=True)


def test_read_only_registry_does_not_create_wal_sidecars_for_checkpointed_database(tmp_path):
    path = tmp_path / "checkpointed.sqlite"
    writable = CompetitionRegistryStore(path)
    writable.register(_competition())
    writable.close()

    before = {item.name for item in tmp_path.iterdir()}
    reader = CompetitionRegistryStore(path, read_only=True)
    assert reader.count_competitions() == 1
    reader.close()
    after = {item.name for item in tmp_path.iterdir()}

    assert after == before
