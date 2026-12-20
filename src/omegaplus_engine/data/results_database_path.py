"""Fail-closed startup resolution for the results SQLite database.

This module is read-only with respect to SQLite. It must run before any worker
opens a writable results connection. Existing installations without an
activation journal require an explicit legacy-mode opt-in; no journal is
created implicitly.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sqlite3

from omegaplus_engine.data.results_activation import ResultsActivationJournal


@dataclass(frozen=True, slots=True)
class ResultsDatabaseResolution:
    path: Path
    mode: str
    generation: int | None = None
    migration_id: str | None = None


def _absolute_without_symlink_alias(path: str | Path, *, field: str) -> Path:
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    # Reject symlinks in every existing component. Resolving first and silently
    # accepting an alias would make the configured path differ from journal identity.
    current = Path(candidate.anchor)
    for part in candidate.parts[1:]:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"{field} must not contain symlink components: {current}")
    normalized = Path(candidate.as_posix())
    if normalized != Path(candidate.resolve(strict=False).as_posix()):
        raise ValueError(f"{field} contains a path alias: {candidate}")
    return normalized


def _validate_read_only_database(path: Path) -> None:
    if not path.is_file():
        raise ValueError(f"results database is missing: {path}")
    db = sqlite3.connect(
        f"file:{path.as_posix()}?mode=ro", uri=True, timeout=10
    )
    try:
        result = db.execute("PRAGMA integrity_check").fetchone()
        if result is None or result[0] != "ok":
            raise ValueError(f"results database integrity check failed: {path}")
        foreign_key_errors = db.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_key_errors:
            raise ValueError(f"results database foreign-key check failed: {path}")
    finally:
        db.close()


def resolve_results_database(
    configured_path: str | Path,
    *,
    journal_path: str | Path,
    allow_legacy_without_journal: bool = False,
) -> ResultsDatabaseResolution:
    """Resolve and verify the only writable results DB path before startup.

    A missing journal is accepted only for an existing database when the
    deployment explicitly opts into legacy mode. A present journal always
    takes precedence and must agree exactly with configured active path.
    Recovery may atomically restore/finish a journaled transition; it never
    opens a writable SQLite connection.
    """
    if not isinstance(allow_legacy_without_journal, bool):
        raise ValueError("allow_legacy_without_journal must be a boolean")

    active = _absolute_without_symlink_alias(configured_path, field="results database path")
    journal_file = _absolute_without_symlink_alias(journal_path, field="activation journal path")
    if active.parent != journal_file.parent:
        raise ValueError("results database and activation journal must share one directory")
    if active == journal_file:
        raise ValueError("results database path cannot equal activation journal path")

    if not journal_file.exists():
        if not allow_legacy_without_journal:
            raise RuntimeError(
                "results activation journal is absent; explicit legacy-mode configuration is required"
            )
        _validate_read_only_database(active)
        return ResultsDatabaseResolution(path=active, mode="explicit_legacy")

    journal = ResultsActivationJournal(journal_file)
    # Validate configured identity before recovery: recovery can atomically
    # replace the active file, so a misconfigured worker must not trigger it.
    initial_record = journal._read()
    journal_active = _absolute_without_symlink_alias(
        initial_record.active_path, field="journal active database path"
    )
    if journal_active != active:
        raise RuntimeError(
            "configured results database path disagrees with activation journal"
        )
    record = journal.recover()
    if record.state == "prepared":
        raise RuntimeError(
            "results activation is prepared but not finalized; writable startup is blocked"
        )
    _validate_read_only_database(active)

    return ResultsDatabaseResolution(
        path=active,
        mode=record.state,
        generation=record.generation,
        migration_id=record.migration_id,
    )
