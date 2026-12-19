from datetime import datetime, timezone
import sqlite3

import pytest
import omegaplus_engine.data.results_migration as results_migration

from omegaplus_engine.data.match_store import CanonicalMatchStore
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_backfill_worker import ResultsBackfillCursor
from omegaplus_engine.data.results_migration import migrate_legacy_results
from omegaplus_engine.data.results_page_store import ResultsPageStore


NOW = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)


def make_sources(tmp_path):
    match_path = tmp_path / "legacy-matches.sqlite"
    scheduler_path = tmp_path / "legacy-scheduler.sqlite"
    match = CanonicalMatchStore(match_path)
    record = MatchRecord(
        match_id="fixture-77",
        kickoff_utc=datetime(2026, 12, 18, 15, tzinfo=timezone.utc),
        competition="Test League",
        home_team="Home",
        away_team="Away",
        home_goals=2,
        away_goals=1,
        source="api-football",
        retrieved_at_utc=datetime(2026, 12, 18, 17, tzinfo=timezone.utc),
    )
    match.record_observation(record)
    match.close()

    cursor = ResultsBackfillCursor(scheduler_path)
    cursor.initialize(start_date="2026-12-18", today=NOW.date(), now=NOW)
    with sqlite3.connect(scheduler_path) as db:
        db.execute(
            """INSERT INTO results_backfill_events
               (requested_date,page,event_type,completed_results_new,
                completed_results_reused,non_final_or_unsettled_skipped,occurred_at)
               VALUES ('2026-12-18',1,'page_imported',1,0,0,?)""",
            (NOW.isoformat(),),
        )
        # Model the independent statistics collector's scheduler table in
        # this shared legacy scheduler fixture. The results migration must leave it untouched.
        db.execute(
            """CREATE TABLE provider_poll_state (
                provider_id TEXT PRIMARY KEY,
                interval_seconds INTEGER NOT NULL,
                next_poll_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        db.execute(
            """INSERT INTO provider_poll_state
               (provider_id,interval_seconds,next_poll_at,updated_at)
               VALUES ('statistics-collector',900,?,?)""",
            (NOW.isoformat(), NOW.isoformat()),
        )
    return match_path, scheduler_path


def test_migration_preserves_legacy_evidence_and_restores_cursor(tmp_path):
    match_path, scheduler_path = make_sources(tmp_path)
    destination = tmp_path / "new-results.sqlite"

    result = migrate_legacy_results(
        match_database=match_path,
        scheduler_database=scheduler_path,
        destination_database=destination,
        migration_id="migration-test-1",
        now=NOW,
    )

    assert result["status"] == "migrated"
    assert result["row_counts"] == {
        "match_observations": 1,
        "results_backfill_cursor": 1,
        "results_backfill_events": 1,
    }
    store = ResultsPageStore(destination)
    cursor = store.cursor()
    assert cursor["start_date"] == "2026-12-18"
    assert cursor["current_date"] == "2026-12-18"
    assert cursor["current_page"] == 1
    canonical = CanonicalMatchStore(destination)
    legacy_canonical = CanonicalMatchStore(match_path)
    assert canonical.all_observations() == legacy_canonical.all_observations()
    assert canonical.observation_count() == 1
    canonical.close()
    legacy_canonical.close()
    with sqlite3.connect(destination) as db:
        archived = db.execute(
            """SELECT row_json FROM legacy_results_migration_rows
               WHERE migration_id='migration-test-1' AND source_table='match_observations'"""
        ).fetchone()[0]
        assert '"observation_fingerprint"' in archived
        assert db.execute(
            "SELECT COUNT(*) FROM legacy_results_migration_rows WHERE source_table='results_backfill_events'"
        ).fetchone()[0] == 1

    # Statistics collector state remains in its original scheduler database.
    with sqlite3.connect(scheduler_path) as db:
        assert db.execute(
            "SELECT COUNT(*) FROM provider_poll_state WHERE provider_id='statistics-collector'"
        ).fetchone()[0] == 1


def test_migration_retry_is_idempotent_for_same_source_digest(tmp_path):
    match_path, scheduler_path = make_sources(tmp_path)
    destination = tmp_path / "new-results.sqlite"
    kwargs = dict(
        match_database=match_path,
        scheduler_database=scheduler_path,
        destination_database=destination,
        migration_id="migration-retry",
        now=NOW,
    )
    first = migrate_legacy_results(**kwargs)
    second = migrate_legacy_results(**kwargs)
    assert first["status"] == "migrated"
    assert second["status"] == "already_migrated"
    assert first["source_digest"] == second["source_digest"]


def test_migration_retry_rejects_incomplete_destination_archive(tmp_path):
    match_path, scheduler_path = make_sources(tmp_path)
    destination = tmp_path / "new-results.sqlite"
    kwargs = dict(
        match_database=match_path,
        scheduler_database=scheduler_path,
        destination_database=destination,
        migration_id="migration-damaged-destination",
        now=NOW,
    )
    migrate_legacy_results(**kwargs)
    with sqlite3.connect(destination) as db:
        db.execute(
            """DELETE FROM legacy_results_migration_rows
               WHERE migration_id=? AND source_table='match_observations'""",
            ("migration-damaged-destination",),
        )
    with pytest.raises(RuntimeError, match="archive is incomplete"):
        migrate_legacy_results(**kwargs)


def test_migration_rejects_changed_source_under_same_migration_id(tmp_path):
    match_path, scheduler_path = make_sources(tmp_path)
    destination = tmp_path / "new-results.sqlite"
    kwargs = dict(
        match_database=match_path,
        scheduler_database=scheduler_path,
        destination_database=destination,
        migration_id="migration-conflict",
        now=NOW,
    )
    migrate_legacy_results(**kwargs)
    match = CanonicalMatchStore(match_path)
    match.record_observation(MatchRecord(
        match_id="fixture-78",
        kickoff_utc=datetime(2026, 12, 18, 16, tzinfo=timezone.utc),
        competition="Test League",
        home_team="Home 2",
        away_team="Away 2",
        home_goals=1,
        away_goals=1,
        source="api-football",
        retrieved_at_utc=datetime(2026, 12, 18, 18, tzinfo=timezone.utc),
    ))
    match.close()
    with pytest.raises(ValueError, match="different source digests"):
        migrate_legacy_results(**kwargs)


def test_migration_rejects_destination_aliasing_source(tmp_path):
    match_path, scheduler_path = make_sources(tmp_path)
    with pytest.raises(ValueError, match="distinct"):
        migrate_legacy_results(
            match_database=match_path,
            scheduler_database=scheduler_path,
            destination_database=match_path,
            migration_id="bad-path",
            now=NOW,
        )


def test_migration_digest_includes_results_schema_changes(tmp_path):
    match_path, scheduler_path = make_sources(tmp_path)
    destination = tmp_path / "new-results.sqlite"
    kwargs = dict(
        match_database=match_path,
        scheduler_database=scheduler_path,
        destination_database=destination,
        migration_id="migration-schema-conflict",
        now=NOW,
    )
    migrate_legacy_results(**kwargs)
    # A new index changes the results-owned schema even when all rows are identical.
    with sqlite3.connect(match_path) as db:
        db.execute(
            "CREATE INDEX idx_test_schema_change ON match_observations(match_id)"
        )
    with pytest.raises(ValueError, match="unsupported legacy results schema contract"):
        migrate_legacy_results(**kwargs)



@pytest.mark.parametrize(
    "ddl",
    [
        "CREATE INDEX idx_unapproved_results ON match_observations(match_id)",
        """CREATE TRIGGER unapproved_results_trigger
           BEFORE INSERT ON match_observations
           BEGIN SELECT RAISE(ABORT, 'blocked'); END""",
    ],
)
def test_migration_rejects_unapproved_results_schema_objects(tmp_path, ddl):
    match_path, scheduler_path = make_sources(tmp_path)
    with sqlite3.connect(match_path) as db:
        db.execute(ddl)

    with pytest.raises(ValueError, match="unsupported legacy results schema contract"):
        migrate_legacy_results(
            match_database=match_path,
            scheduler_database=scheduler_path,
            destination_database=tmp_path / "new-results.sqlite",
            migration_id="migration-unapproved-schema",
            now=NOW,
        )

def test_migration_rejects_changed_table_check_constraint(tmp_path):
    match_path, scheduler_path = make_sources(tmp_path)
    with sqlite3.connect(match_path) as db:
        db.execute("ALTER TABLE match_observations RENAME TO match_observations_legacy")
        db.execute(
            """CREATE TABLE match_observations (
                observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                match_id TEXT NOT NULL,
                kickoff_utc TEXT NOT NULL,
                competition TEXT NOT NULL,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                home_goals INTEGER NOT NULL CHECK(home_goals > 0),
                away_goals INTEGER NOT NULL CHECK(away_goals >= 0),
                source TEXT NOT NULL,
                retrieved_at_utc TEXT NOT NULL,
                observation_fingerprint TEXT NOT NULL UNIQUE,
                inserted_at_utc TEXT NOT NULL DEFAULT
                    (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            )"""
        )
        db.execute(
            """INSERT INTO match_observations
               SELECT * FROM match_observations_legacy"""
        )
        db.execute("DROP TABLE match_observations_legacy")
        db.execute(
            """CREATE INDEX idx_match_observations_match_source
               ON match_observations(match_id, source, retrieved_at_utc)"""
        )
        db.execute(
            """CREATE TRIGGER match_observations_no_update
               BEFORE UPDATE ON match_observations
               BEGIN SELECT RAISE(ABORT, 'match observations are append-only'); END"""
        )
        db.execute(
            """CREATE TRIGGER match_observations_no_delete
               BEFORE DELETE ON match_observations
               BEGIN SELECT RAISE(ABORT, 'match observations are append-only'); END"""
        )

    with pytest.raises(ValueError, match="unsupported legacy results schema contract"):
        migrate_legacy_results(
            match_database=match_path,
            scheduler_database=scheduler_path,
            destination_database=tmp_path / "new-results.sqlite",
            migration_id="migration-changed-check",
            now=NOW,
        )

def test_migration_rejects_source_mutation_between_snapshots(tmp_path, monkeypatch):
    match_path, scheduler_path = make_sources(tmp_path)
    original_read_snapshot = results_migration._read_snapshot
    calls = 0

    def read_snapshot_with_source_mutation(source, target, expected):
        nonlocal calls
        result = original_read_snapshot(source, target, expected)
        calls += 1
        if calls == 2:
            with sqlite3.connect(scheduler_path) as db:
                db.execute(
                    """INSERT INTO results_backfill_events
                       (requested_date,page,event_type,completed_results_new,
                        completed_results_reused,non_final_or_unsettled_skipped,occurred_at)
                       VALUES ('2026-12-19',1,'concurrent_change',0,0,0,?)""",
                    (NOW.isoformat(),),
                )
        return result

    monkeypatch.setattr(
        results_migration, "_read_snapshot", read_snapshot_with_source_mutation
    )
    with pytest.raises(RuntimeError, match="changed during migration"):
        results_migration.migrate_legacy_results(
            match_database=match_path,
            scheduler_database=scheduler_path,
            destination_database=tmp_path / "new-results.sqlite",
            migration_id="migration-source-mutation",
            now=NOW,
        )

def test_migration_refuses_nonempty_canonical_destination(tmp_path):
    match_path, scheduler_path = make_sources(tmp_path)
    destination = tmp_path / "new-results.sqlite"
    destination_store = CanonicalMatchStore(destination)
    destination_store.record_observation(MatchRecord(
        match_id="unrelated",
        kickoff_utc=datetime(2026, 12, 18, 15, tzinfo=timezone.utc),
        competition="Test League",
        home_team="Other Home",
        away_team="Other Away",
        home_goals=0,
        away_goals=0,
        source="existing",
        retrieved_at_utc=datetime(2026, 12, 18, 17, tzinfo=timezone.utc),
    ))
    destination_store.close()

    with pytest.raises(RuntimeError, match="not empty"):
        migrate_legacy_results(
            match_database=match_path,
            scheduler_database=scheduler_path,
            destination_database=destination,
            migration_id="migration-nonempty-destination",
            now=NOW,
        )

