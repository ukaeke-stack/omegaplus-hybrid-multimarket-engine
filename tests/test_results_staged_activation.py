from __future__ import annotations

import json
import sqlite3

import pytest

import omegaplus_engine.data.results_staged_activation as activation

from omegaplus_engine.data.results_staged_activation import (
    _atomic_json,
    _digest_file,
    activate_staged_results_migration,
    recover_staged_results_activation,
    rollback_staged_results_activation,
)


def make_db(path, value):
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE marker (value TEXT NOT NULL)")
        db.execute("INSERT INTO marker VALUES (?)", (value,))


def read_marker(path):
    with sqlite3.connect(path) as db:
        return db.execute("SELECT value FROM marker").fetchone()[0]


def make_journal(tmp_path):
    active = tmp_path / "active.sqlite"
    stage = tmp_path / ".active.m1.staged"
    backup = tmp_path / "active.sqlite.m1.rollback"
    journal = tmp_path / ".active.m1.activation.json"
    scheduler = tmp_path / "scheduler.sqlite"
    make_db(active, "old")
    make_db(stage, "new")
    payload = {
        "version": 1,
        "migration_id": "m1",
        "scheduler_database": str(scheduler.resolve()),
        "active_database": str(active),
        "staged_database": str(stage),
        "backup_database": str(backup),
        "stage_digest": _digest_file(stage),
        "migration_source_digest": "sha256:source",
        "status": "staged",
    }
    _atomic_json(journal, payload)
    return active, stage, backup, journal


def test_activation_preserves_rollback_copy_and_can_restore_it(tmp_path):
    active, stage, backup, journal = make_journal(tmp_path)

    result = activate_staged_results_migration(
        journal_path=journal, maintenance_confirmed=True
    )
    assert result["status"] == "activated"
    assert read_marker(active) == "new"
    assert read_marker(backup) == "old"
    assert not stage.exists()
    assert recover_staged_results_activation(journal_path=journal)["status"] == "activated"

    rolled_back = rollback_staged_results_activation(
        journal_path=journal, maintenance_confirmed=True
    )
    assert rolled_back["status"] == "rolled_back"
    assert read_marker(active) == "old"
    assert read_marker(active.with_name("active.sqlite.m1.failed")) == "new"


def test_activation_requires_explicit_maintenance_attestation(tmp_path):
    _, _, _, journal = make_journal(tmp_path)
    with pytest.raises(ValueError, match="maintenance confirmation"):
        activate_staged_results_migration(
            journal_path=journal, maintenance_confirmed=False
        )


def test_recovery_classifies_crash_after_backup_rename(tmp_path):
    active, stage, backup, journal = make_journal(tmp_path)
    active.replace(backup)
    result = recover_staged_results_activation(journal_path=journal)
    assert result == {
        "status": "restore_backup_required",
        "backup_database": str(backup),
    }
    assert not active.exists()
    assert stage.exists()


def test_activation_rejects_modified_staged_database(tmp_path):
    active, stage, _, journal = make_journal(tmp_path)
    with sqlite3.connect(stage) as db:
        db.execute("INSERT INTO marker VALUES ('tampered')")
    with pytest.raises(RuntimeError, match="digest changed"):
        activate_staged_results_migration(
            journal_path=journal, maintenance_confirmed=True
        )
    assert read_marker(active) == "old"


def test_activation_refuses_wal_sidecars_on_active_database(tmp_path):
    active, _, _, journal = make_journal(tmp_path)
    sidecar = active.with_name(active.name + "-wal")
    sidecar.write_bytes(b"active writer marker")
    with pytest.raises(RuntimeError, match="WAL/SHM sidecars"):
        activate_staged_results_migration(
            journal_path=journal, maintenance_confirmed=True
        )
    assert read_marker(active) == "old"



def test_recovery_classifies_crash_after_activating_journal_write(tmp_path, monkeypatch):
    active, stage, backup, journal = make_journal(tmp_path)
    original = activation._atomic_json

    def crash_after_activating(path, payload):
        original(path, payload)
        if payload.get("status") == "activating":
            raise RuntimeError("simulated crash after activating journal")

    monkeypatch.setattr(activation, "_atomic_json", crash_after_activating)
    with pytest.raises(RuntimeError, match="simulated crash"):
        activate_staged_results_migration(
            journal_path=journal, maintenance_confirmed=True
        )

    result = recover_staged_results_activation(journal_path=journal)
    assert result["status"] == "staged_not_activated"
    assert read_marker(active) == "old"
    assert stage.exists()
    assert not backup.exists()


def test_recovery_classifies_crash_after_backup_moved_journal_write(tmp_path, monkeypatch):
    active, stage, backup, journal = make_journal(tmp_path)
    original = activation._atomic_json

    def crash_after_backup_moved(path, payload):
        original(path, payload)
        if payload.get("status") == "backup_moved":
            raise RuntimeError("simulated crash after backup journal")

    monkeypatch.setattr(activation, "_atomic_json", crash_after_backup_moved)
    with pytest.raises(RuntimeError, match="simulated crash"):
        activate_staged_results_migration(
            journal_path=journal, maintenance_confirmed=True
        )

    result = recover_staged_results_activation(journal_path=journal)
    assert result["status"] == "restore_backup_required"
    assert not active.exists()
    assert stage.exists()
    assert read_marker(backup) == "old"


def test_recovery_classifies_crash_after_staged_database_promotion(tmp_path, monkeypatch):
    active, stage, backup, journal = make_journal(tmp_path)
    original = activation.os.replace

    def crash_after_promotion(source, destination):
        original(source, destination)
        if str(source) == str(stage) and str(destination) == str(active):
            raise RuntimeError("simulated crash after stage promotion")

    monkeypatch.setattr(activation.os, "replace", crash_after_promotion)
    with pytest.raises(RuntimeError, match="simulated crash"):
        activate_staged_results_migration(
            journal_path=journal, maintenance_confirmed=True
        )

    result = recover_staged_results_activation(journal_path=journal)
    assert result["status"] == "activation_completed_journal_pending"
    assert read_marker(active) == "new"
    assert read_marker(backup) == "old"
    assert not stage.exists()


def test_recovery_classifies_crash_after_active_database_moves_to_backup(tmp_path, monkeypatch):
    active, stage, backup, journal = make_journal(tmp_path)
    original = activation.os.replace

    def crash_after_backup(source, destination):
        original(source, destination)
        if str(source) == str(active) and str(destination) == str(backup):
            raise RuntimeError("simulated crash after backup rename")

    monkeypatch.setattr(activation.os, "replace", crash_after_backup)
    with pytest.raises(RuntimeError, match="simulated crash"):
        activate_staged_results_migration(
            journal_path=journal, maintenance_confirmed=True
        )

    result = recover_staged_results_activation(journal_path=journal)
    assert result["status"] == "restore_backup_required"
    assert not active.exists()
    assert stage.exists()
    assert read_marker(backup) == "old"


def test_recovery_classifies_crash_after_failed_database_rename_during_rollback(tmp_path, monkeypatch):
    active, _, backup, journal = make_journal(tmp_path)
    activate_staged_results_migration(
        journal_path=journal, maintenance_confirmed=True
    )
    failed = active.with_name("active.sqlite.m1.failed")
    original = activation.os.replace

    def crash_after_failed_archive(source, destination):
        original(source, destination)
        if str(source) == str(active) and str(destination) == str(failed):
            raise RuntimeError("simulated crash after failed archive")

    monkeypatch.setattr(activation.os, "replace", crash_after_failed_archive)
    with pytest.raises(RuntimeError, match="simulated crash"):
        rollback_staged_results_activation(
            journal_path=journal, maintenance_confirmed=True
        )

    result = recover_staged_results_activation(journal_path=journal)
    assert result["status"] == "rollback_restore_backup_required"
    assert not active.exists()
    assert read_marker(backup) == "old"
    assert read_marker(failed) == "new"


def test_recovery_classifies_crash_after_backup_restored_during_rollback(tmp_path, monkeypatch):
    active, _, backup, journal = make_journal(tmp_path)
    activate_staged_results_migration(
        journal_path=journal, maintenance_confirmed=True
    )
    failed = active.with_name("active.sqlite.m1.failed")
    original = activation.os.replace

    def crash_after_restore(source, destination):
        original(source, destination)
        if str(source) == str(backup) and str(destination) == str(active):
            raise RuntimeError("simulated crash after backup restore")

    monkeypatch.setattr(activation.os, "replace", crash_after_restore)
    with pytest.raises(RuntimeError, match="simulated crash"):
        rollback_staged_results_activation(
            journal_path=journal, maintenance_confirmed=True
        )

    result = recover_staged_results_activation(journal_path=journal)
    assert result["status"] == "rollback_completed_journal_pending"
    assert read_marker(active) == "old"
    assert read_marker(failed) == "new"
    assert not backup.exists()


def test_rollback_refuses_to_claim_success_without_a_prior_database(tmp_path):
    active, stage, backup, journal = make_journal(tmp_path)
    active.unlink()
    result = activate_staged_results_migration(
        journal_path=journal, maintenance_confirmed=True
    )
    assert result["status"] == "activated"
    assert not backup.exists()

    with pytest.raises(RuntimeError, match="verified prior database is unavailable"):
        rollback_staged_results_activation(
            journal_path=journal, maintenance_confirmed=True
        )
    assert read_marker(active) == "new"
    assert not backup.exists()
