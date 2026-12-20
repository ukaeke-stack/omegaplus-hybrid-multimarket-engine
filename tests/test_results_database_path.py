from __future__ import annotations

import sqlite3

import pytest

from omegaplus_engine.data.results_activation import ResultsActivationJournal
from omegaplus_engine.data.results_database_path import resolve_results_database


def make_db(path, value: str) -> None:
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE evidence (value TEXT NOT NULL)")
        db.execute("INSERT INTO evidence VALUES (?)", (value,))


def prepared(tmp_path):
    active = tmp_path / "results.sqlite"
    candidate = tmp_path / "results.candidate.sqlite"
    backup = tmp_path / "results.backup.sqlite"
    journal_path = tmp_path / "results.activation.json"
    make_db(active, "legacy")
    make_db(candidate, "candidate")
    journal = ResultsActivationJournal(journal_path)
    journal.prepare(
        active_path=active,
        candidate_path=candidate,
        backup_path=backup,
        generation=3,
        migration_id="migration-3",
    )
    return active, candidate, backup, journal_path, journal


def test_missing_journal_requires_explicit_legacy_mode(tmp_path):
    active = tmp_path / "results.sqlite"
    make_db(active, "legacy")
    with pytest.raises(RuntimeError, match="explicit legacy-mode"):
        resolve_results_database(active, journal_path=tmp_path / "activation.json")

    result = resolve_results_database(
        active,
        journal_path=tmp_path / "activation.json",
        allow_legacy_without_journal=True,
    )
    assert result.path == active
    assert result.mode == "explicit_legacy"


def test_missing_database_is_not_silently_created_in_legacy_mode(tmp_path):
    with pytest.raises(ValueError, match="missing"):
        resolve_results_database(
            tmp_path / "missing.sqlite",
            journal_path=tmp_path / "activation.json",
            allow_legacy_without_journal=True,
        )
    assert not (tmp_path / "missing.sqlite").exists()


def test_prepared_activation_blocks_writable_startup(tmp_path):
    active, _, _, journal_path, _ = prepared(tmp_path)
    with pytest.raises(RuntimeError, match="prepared but not finalized"):
        resolve_results_database(active, journal_path=journal_path)


def test_activated_and_rolled_back_states_resolve_verified_database(tmp_path):
    active, _, backup, journal_path, journal = prepared(tmp_path)
    activated = journal.activate()
    assert activated.state == "activated"

    result = resolve_results_database(active, journal_path=journal_path)
    assert result.path == active
    assert result.mode == "activated"
    assert result.generation == 3
    assert result.migration_id == "migration-3"

    rolled_back = journal.rollback()
    assert rolled_back.state == "rolled_back"
    result = resolve_results_database(active, journal_path=journal_path)
    assert result.mode == "rolled_back"
    assert result.path == active
    assert backup.exists()


def test_configured_path_must_match_journal_active_path(tmp_path):
    active, _, _, journal_path, _ = prepared(tmp_path)
    wrong = tmp_path / "other.sqlite"
    make_db(wrong, "other")
    with pytest.raises(RuntimeError, match="disagrees"):
        resolve_results_database(wrong, journal_path=journal_path)


def test_database_and_journal_must_share_directory(tmp_path):
    active = tmp_path / "results.sqlite"
    make_db(active, "legacy")
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(ValueError, match="share one directory"):
        resolve_results_database(active, journal_path=other / "activation.json")


def test_symlinked_database_path_is_rejected(tmp_path):
    active = tmp_path / "results.sqlite"
    make_db(active, "legacy")
    alias = tmp_path / "alias.sqlite"
    try:
        alias.symlink_to(active)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")
    with pytest.raises(ValueError, match="symlink"):
        resolve_results_database(
            alias,
            journal_path=tmp_path / "activation.json",
            allow_legacy_without_journal=True,
        )


def test_recovery_runs_before_database_is_returned(tmp_path):
    active, candidate, _, journal_path, _ = prepared(tmp_path)
    # Simulate power loss after the atomic active-path replacement but before
    # the journal could be advanced from prepared to activated.
    import os
    os.replace(candidate, active)

    result = resolve_results_database(active, journal_path=journal_path)
    assert result.mode == "activated"
    assert result.path == active



def test_corrupt_journal_fails_closed(tmp_path):
    active = tmp_path / "results.sqlite"
    make_db(active, "legacy")
    journal_path = tmp_path / "results.activation.json"
    journal_path.write_text('{"state":"activated"}', encoding="utf-8")
    with pytest.raises(ValueError, match="fields do not match|missing or malformed"):
        resolve_results_database(active, journal_path=journal_path)


def test_activated_database_digest_mismatch_fails_closed(tmp_path):
    active, _, _, journal_path, journal = prepared(tmp_path)
    journal.activate()
    with sqlite3.connect(active) as db:
        db.execute("INSERT INTO evidence VALUES ('tampered')")
    with pytest.raises(RuntimeError, match="digests disagree"):
        resolve_results_database(active, journal_path=journal_path)


def test_missing_preserved_backup_fails_closed(tmp_path):
    active, _, backup, journal_path, journal = prepared(tmp_path)
    journal.activate()
    backup.unlink()
    with pytest.raises(RuntimeError, match="digests disagree"):
        resolve_results_database(active, journal_path=journal_path)


def test_symlinked_parent_directory_is_rejected(tmp_path):
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    active = real_dir / "results.sqlite"
    make_db(active, "legacy")
    alias_dir = tmp_path / "alias"
    try:
        alias_dir.symlink_to(real_dir, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks are unavailable on this platform")
    with pytest.raises(ValueError, match="symlink"):
        resolve_results_database(
            alias_dir / "results.sqlite",
            journal_path=alias_dir / "activation.json",
            allow_legacy_without_journal=True,
        )
