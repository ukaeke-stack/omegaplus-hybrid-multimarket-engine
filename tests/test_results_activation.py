from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest

from omegaplus_engine.data.results_activation import ResultsActivationJournal


def make_db(path, value: str) -> None:
    db = sqlite3.connect(path)
    try:
        db.execute("CREATE TABLE evidence (value TEXT NOT NULL)")
        db.execute("INSERT INTO evidence VALUES (?)", (value,))
        db.commit()
    finally:
        db.close()


def read_value(path) -> str:
    with sqlite3.connect(path) as db:
        return db.execute("SELECT value FROM evidence").fetchone()[0]


def setup_activation(tmp_path):
    active = tmp_path / "results.sqlite"
    candidate = tmp_path / "results.sqlite.staging.m1"
    backup = tmp_path / "results.sqlite.backup.m1"
    journal_path = tmp_path / "results.sqlite.activation.json"
    make_db(active, "legacy")
    make_db(candidate, "candidate")
    journal = ResultsActivationJournal(journal_path)
    record = journal.prepare(
        active_path=active,
        candidate_path=candidate,
        backup_path=backup,
        generation=1,
        migration_id="m1",
    )
    return journal, active, candidate, backup, record


def test_prepare_activate_and_rollback_preserve_previous_database(tmp_path):
    journal, active, candidate, backup, record = setup_activation(tmp_path)
    assert record.state == "prepared"
    assert read_value(active) == "legacy"
    assert read_value(backup) == "legacy"
    assert read_value(candidate) == "candidate"

    activated = journal.activate()
    assert activated.state == "activated"
    assert read_value(active) == "candidate"
    assert not candidate.exists()
    assert read_value(backup) == "legacy"

    rolled_back = journal.rollback()
    assert rolled_back.state == "rolled_back"
    assert read_value(active) == "legacy"
    assert read_value(backup) == "legacy"
    assert journal.recover().state == "rolled_back"


def test_recovery_recognizes_crash_after_atomic_replace_before_journal_update(tmp_path):
    journal, active, candidate, backup, record = setup_activation(tmp_path)
    os.replace(candidate, active)

    recovered = journal.recover()
    assert recovered.state == "activated"
    assert read_value(active) == "candidate"
    assert read_value(backup) == "legacy"


def test_recovery_restores_backup_if_active_path_is_missing(tmp_path):
    journal, active, candidate, backup, record = setup_activation(tmp_path)
    active.unlink()

    recovered = journal.recover()
    assert recovered.state == "rolled_back"
    assert read_value(active) == "legacy"
    assert read_value(backup) == "legacy"


def test_prepare_rejects_paths_on_different_filesystems_or_directories(tmp_path):
    active = tmp_path / "active.sqlite"
    candidate = tmp_path / "candidate.sqlite"
    backup = tmp_path / "backup.sqlite"
    make_db(active, "active")
    make_db(candidate, "candidate")
    other = tmp_path / "other"
    other.mkdir()
    journal = ResultsActivationJournal(other / "activation.json")

    with pytest.raises(ValueError, match="share one directory"):
        journal.prepare(
            active_path=active,
            candidate_path=candidate,
            backup_path=backup,
            generation=1,
            migration_id="m1",
        )


def test_prepare_rejects_existing_backup_and_journal(tmp_path):
    journal, active, candidate, backup, record = setup_activation(tmp_path)
    with pytest.raises(FileExistsError, match="journal already exists"):
        journal.prepare(
            active_path=active,
            candidate_path=candidate,
            backup_path=tmp_path / "backup-2.sqlite",
            generation=2,
            migration_id="m2",
        )


def test_activation_fails_closed_if_candidate_changes_after_prepare(tmp_path):
    journal, active, candidate, backup, record = setup_activation(tmp_path)
    candidate.unlink()
    make_db(candidate, "tampered")

    with pytest.raises(RuntimeError, match="candidate changed"):
        journal.activate()
    assert read_value(active) == "legacy"
    assert read_value(backup) == "legacy"


def test_rollback_fails_closed_if_active_database_is_modified(tmp_path):
    journal, active, candidate, backup, record = setup_activation(tmp_path)
    journal.activate()
    active.unlink()
    make_db(active, "unexpected")

    with pytest.raises(RuntimeError, match="digests disagree|no longer matches"):
        journal.rollback()


def test_malformed_journal_is_rejected(tmp_path):
    path = tmp_path / "activation.json"
    path.write_text(json.dumps({"state": "activated"}), encoding="utf-8")
    journal = ResultsActivationJournal(path)

    with pytest.raises(ValueError, match="fields do not match"):
        journal.recover()


def test_database_with_uncheckpointed_wal_is_rejected(tmp_path):
    active = tmp_path / "active.sqlite"
    candidate = tmp_path / "candidate.sqlite"
    make_db(active, "active")
    make_db(candidate, "candidate")
    (tmp_path / "active.sqlite-wal").write_bytes(b"pending")
    journal = ResultsActivationJournal(tmp_path / "activation.json")

    with pytest.raises(ValueError, match="WAL/SHM"):
        journal.prepare(
            active_path=active,
            candidate_path=candidate,
            backup_path=tmp_path / "backup.sqlite",
            generation=1,
            migration_id="m1",
        )


def test_recovery_recognizes_crash_after_rollback_replace_before_journal_update(tmp_path):
    journal, active, candidate, backup, record = setup_activation(tmp_path)
    journal.activate()
    # Simulate rollback's durable file replacement without its journal update.
    temporary = active.with_name(f".{active.name}.restoring")
    import shutil
    shutil.copyfile(backup, temporary)
    os.replace(temporary, active)

    recovered = journal.recover()
    assert recovered.state == "rolled_back"
    assert read_value(active) == "legacy"
    assert read_value(backup) == "legacy"


def test_rollback_resumes_a_verified_leftover_restore_temporary(tmp_path):
    journal, active, candidate, backup, record = setup_activation(tmp_path)
    journal.activate()
    temporary = active.with_name(f".{active.name}.restoring")
    import shutil
    shutil.copyfile(backup, temporary)

    rolled_back = journal.rollback()
    assert rolled_back.state == "rolled_back"
    assert read_value(active) == "legacy"
    assert not temporary.exists()


def test_finalized_database_survives_runtime_writes_and_repeated_restarts(tmp_path):
    journal, active, candidate, backup, record = setup_activation(tmp_path)
    journal.activate()
    finalized = journal.finalize()
    assert finalized.state == "finalized"

    # Runtime writes are expected to change the SQLite file digest.
    with sqlite3.connect(active) as db:
        db.execute("CREATE TABLE runtime_results (fixture_id TEXT PRIMARY KEY)")
        db.execute("INSERT INTO runtime_results VALUES ('fixture-1')")
        db.commit()

    first_restart = ResultsActivationJournal(journal.path).recover()
    second_restart = ResultsActivationJournal(journal.path).recover()
    assert first_restart.state == "finalized"
    assert second_restart.state == "finalized"
    with sqlite3.connect(active) as db:
        assert db.execute("SELECT fixture_id FROM runtime_results").fetchone()[0] == "fixture-1"


def test_finalized_database_cannot_be_rolled_back_to_stale_backup(tmp_path):
    journal, active, candidate, backup, record = setup_activation(tmp_path)
    journal.activate()
    journal.finalize()
    with sqlite3.connect(active) as db:
        db.execute("CREATE TABLE runtime_results (fixture_id TEXT PRIMARY KEY)")
        db.execute("INSERT INTO runtime_results VALUES ('fixture-after-cutover')")
        db.commit()

    with pytest.raises(RuntimeError, match="not finalized"):
        journal.rollback()
    with sqlite3.connect(active) as db:
        assert db.execute("SELECT fixture_id FROM runtime_results").fetchone()[0] == "fixture-after-cutover"


def test_finalized_recovery_fails_closed_if_activation_identity_is_removed(tmp_path):
    journal, active, candidate, backup, record = setup_activation(tmp_path)
    journal.activate()
    journal.finalize()
    with sqlite3.connect(active) as db:
        db.execute("DROP TABLE omegaplus_activation_identity")
        db.commit()

    with pytest.raises(RuntimeError, match="identity or preserved backup"):
        journal.recover()


def test_finalized_recovery_still_checks_preserved_backup_digest(tmp_path):
    journal, active, candidate, backup, record = setup_activation(tmp_path)
    journal.activate()
    journal.finalize()
    backup.unlink()
    make_db(backup, "tampered")

    with pytest.raises(RuntimeError, match="identity or preserved backup"):
        journal.recover()


def test_finalized_recovery_reads_committed_wal_without_checkpointing(tmp_path):
    journal, active, candidate, backup, record = setup_activation(tmp_path)
    journal.activate()
    journal.finalize()
    db = sqlite3.connect(active)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE wal_runtime (value TEXT)")
        db.execute("INSERT INTO wal_runtime VALUES ('committed-in-wal')")
        db.commit()

        wal_path = Path(str(active) + "-wal")
        assert wal_path.exists()
        recovered = ResultsActivationJournal(journal.path).recover()
        assert recovered.state == "finalized"
        assert wal_path.exists()
        assert db.execute("SELECT value FROM wal_runtime").fetchone()[0] == "committed-in-wal"
    finally:
        db.close()



def test_activation_identity_rejects_update_and_delete(tmp_path):
    journal, active, candidate, backup, record = setup_activation(tmp_path)
    journal.activate()
    journal.finalize()

    with sqlite3.connect(active) as db:
        with pytest.raises(sqlite3.IntegrityError, match="activation identity is immutable"):
            db.execute(
                "UPDATE omegaplus_activation_identity SET migration_id='tampered' "
                "WHERE singleton=1"
            )
        with pytest.raises(sqlite3.IntegrityError, match="activation identity is immutable"):
            db.execute("DELETE FROM omegaplus_activation_identity WHERE singleton=1")

    recovered = ResultsActivationJournal(journal.path).recover()
    assert recovered.state == "finalized"
