from pathlib import Path
import sqlite3

import pytest

from omegaplus_engine.data.fixture_migrations import Migration, apply_migrations
from omegaplus_engine.data.fixture_database import (
    FixtureDatabase,
    FixtureDatabaseSettings,
)


def test_environment_configuration_uses_documented_default_and_trust_allowlist():
    settings = FixtureDatabaseSettings.from_env({
        "OMEGAPLUS_TRUSTED_FIXTURE_SOURCE_IDS": "official-a, licensed-b "
    })
    assert settings.database_path == Path("var/omegaplus/fixtures.sqlite3")
    assert settings.trusted_source_ids == ("official-a", "licensed-b")


@pytest.mark.parametrize("path", ["", ":memory:", "file:fixtures?mode=memory"])
def test_settings_reject_non_persistent_or_invalid_paths(path):
    with pytest.raises(ValueError):
        FixtureDatabaseSettings(Path(path))


def test_environment_rejects_empty_database_path():
    with pytest.raises(ValueError, match="cannot be empty"):
        FixtureDatabaseSettings.from_env({"OMEGAPLUS_DATABASE_PATH": "  "})


def test_settings_reject_duplicate_or_blank_trusted_source_ids():
    with pytest.raises(ValueError, match="unique"):
        FixtureDatabaseSettings(Path("fixtures.sqlite"), ("feed-a", "feed-a"))
    with pytest.raises(ValueError, match="non-empty"):
        FixtureDatabaseSettings(Path("fixtures.sqlite"), ("feed-a", " "))


def test_open_creates_parent_and_reports_ready_without_exposing_path(tmp_path):
    path = tmp_path / "nested" / "fixtures.sqlite3"
    database = FixtureDatabase(FixtureDatabaseSettings(path))
    store = database.open()
    assert path.is_file()
    assert store.summary()["observations"] == 0
    health = database.health()
    assert health == {
        "status": "ready",
        "schema_version": 1,
        "observations": 0,
        "fixtures": 0,
    }
    assert str(path) not in str(health)
    database.close()
    assert database.health()["status"] == "not_ready"


def test_context_manager_closes_store_and_persists_schema(tmp_path):
    path = tmp_path / "fixtures.sqlite3"
    with FixtureDatabase(FixtureDatabaseSettings(path)) as database:
        assert database.health()["status"] == "ready"
        database.store.record_observations([_fixture()])
    with FixtureDatabase(FixtureDatabaseSettings(path)) as reopened:
        assert reopened.health()["schema_version"] == 1
        assert reopened.store.summary()["observations"] == 1


def test_open_rejects_directory_as_database_file(tmp_path):
    directory = tmp_path / "db"
    directory.mkdir()
    database = FixtureDatabase(FixtureDatabaseSettings(directory))
    with pytest.raises(ValueError, match="must not be a directory"):
        database.open()
    assert database.health()["status"] == "not_ready"


def test_newer_schema_version_is_rejected_without_downgrade(tmp_path):
    path = tmp_path / "future.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA user_version = 99")
    database = FixtureDatabase(FixtureDatabaseSettings(path))
    with pytest.raises(RuntimeError, match="newer than supported"):
        database.open()
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 99
        assert connection.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE name='fixture_observations'"
        ).fetchone()[0] == 0


def test_trusted_source_configuration_is_passed_to_store(tmp_path):
    database = FixtureDatabase(
        FixtureDatabaseSettings(tmp_path / "trusted.sqlite3", ("official-feed",))
    )
    with database:
        database.store.record_observations([_fixture(verified=True)])


def _fixture(verified=False):
    return {
        "fixture_id": "fixture-1",
        "kickoff_utc": "2026-12-16T15:00:00Z",
        "status": "scheduled",
        "season": "2026/27",
        "competition": {"id": "league-1", "name": "League One"},
        "home_team": {"id": "team-a", "name": "Alpha"},
        "away_team": {"id": "team-b", "name": "Beta"},
        "source": {
            "source_id": "official-feed",
            "provider": "Official Feed",
            "record_id": "record-1",
            "fingerprint": "fingerprint-1",
            "retrieved_at_utc": "2026-12-16T10:00:00Z",
        },
        "verified": verified,
    }


def test_backup_is_consistent_and_does_not_overwrite_existing_file(tmp_path):
    path = tmp_path / "fixtures.sqlite3"
    backup = tmp_path / "backups" / "fixtures.sqlite3"
    database = FixtureDatabase(FixtureDatabaseSettings(path))
    with database:
        database.store.record_observations([_fixture()])
        assert database.backup_to(backup) == backup
        with pytest.raises(FileExistsError):
            database.backup_to(backup)
        database.store.record_observations([_fixture_with_second_source()])
    with sqlite3.connect(backup) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute(
            "SELECT COUNT(*) FROM fixture_observations"
        ).fetchone()[0] == 1


def test_restore_requires_closed_database_and_restores_validated_snapshot(tmp_path):
    path = tmp_path / "fixtures.sqlite3"
    backup = tmp_path / "backup.sqlite3"
    database = FixtureDatabase(FixtureDatabaseSettings(path))
    with database:
        database.store.record_observations([_fixture()])
        database.backup_to(backup)
        with pytest.raises(RuntimeError, match="close the database"):
            database.restore_from(backup)
        database.store.record_observations([_fixture_with_second_source()])
    database.restore_from(backup)
    with database:
        assert database.store.summary()["observations"] == 1


def test_restore_rejects_corrupt_backup_without_changing_database(tmp_path):
    path = tmp_path / "fixtures.sqlite3"
    backup = tmp_path / "corrupt.sqlite3"
    with FixtureDatabase(FixtureDatabaseSettings(path)) as database:
        database.store.record_observations([_fixture()])
    backup.write_bytes(b"not a sqlite database")
    with pytest.raises(sqlite3.DatabaseError):
        database.restore_from(backup)
    with database:
        assert database.store.summary()["observations"] == 1


def test_restore_rejects_backup_with_unsupported_schema_version(tmp_path):
    path = tmp_path / "fixtures.sqlite3"
    backup = tmp_path / "future.sqlite3"
    with FixtureDatabase(FixtureDatabaseSettings(path)) as database:
        database.store.record_observations([_fixture()])
    with sqlite3.connect(backup) as connection:
        connection.execute("PRAGMA user_version = 99")
    with pytest.raises(RuntimeError, match="unsupported schema version"):
        database.restore_from(backup)
    with FixtureDatabase(FixtureDatabaseSettings(path)) as database:
        assert database.store.summary()["observations"] == 1


def _fixture_with_second_source():
    record = _fixture()
    record["source"] = {
        "source_id": "official-feed",
        "provider": "Official Feed",
        "record_id": "record-2",
        "fingerprint": "fingerprint-2",
        "retrieved_at_utc": "2026-12-16T10:05:00Z",
    }
    return record



def test_migration_runner_rejects_gaps_before_changing_database(tmp_path):
    path = tmp_path / "migration-gap.sqlite3"
    with sqlite3.connect(path) as connection:
        with pytest.raises(RuntimeError, match="contiguous"):
            apply_migrations(connection, (
                Migration(1, "first", lambda db: None),
                Migration(3, "third", lambda db: None),
            ))
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 0


def test_migration_runner_rolls_back_schema_and_version_on_failure(tmp_path):
    path = tmp_path / "migration-rollback.sqlite3"

    def create_table(connection):
        connection.execute("CREATE TABLE migration_probe (id INTEGER PRIMARY KEY)")

    def fail(connection):
        connection.execute("CREATE TABLE migration_partial (id INTEGER PRIMARY KEY)")
        raise RuntimeError("migration failed")

    with sqlite3.connect(path) as connection:
        with pytest.raises(RuntimeError, match="migration failed"):
            apply_migrations(connection, (
                Migration(1, "create_probe", create_table),
                Migration(2, "deliberate_failure", fail),
            ))
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 0
        names = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert "migration_probe" not in names
        assert "migration_partial" not in names


def test_migration_runner_applies_each_pending_version_once(tmp_path):
    path = tmp_path / "migration-order.sqlite3"
    applied = []

    def first(connection):
        applied.append(1)
        connection.execute("CREATE TABLE migration_order (version INTEGER)")

    def second(connection):
        applied.append(2)
        connection.execute("INSERT INTO migration_order VALUES (2)")

    migrations = (
        Migration(1, "create_order", first),
        Migration(2, "insert_order", second),
    )
    with sqlite3.connect(path) as connection:
        assert apply_migrations(connection, migrations) == 2
        assert apply_migrations(connection, migrations) == 2
        assert applied == [1, 2]
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
        assert connection.execute("SELECT version FROM migration_order").fetchall() == [(2,)]



@pytest.mark.parametrize(
    "migration",
    [
        Migration(True, "bool-version", lambda db: None),
        Migration(0, "zero-version", lambda db: None),
        Migration(1, " ", lambda db: None),
        Migration(1, "not-callable", None),
    ],
)
def test_migration_runner_rejects_invalid_migration_metadata(tmp_path, migration):
    with sqlite3.connect(tmp_path / "invalid-metadata.sqlite3") as connection:
        with pytest.raises(RuntimeError):
            apply_migrations(connection, (migration,))
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 0
