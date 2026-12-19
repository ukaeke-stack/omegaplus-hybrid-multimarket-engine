"""Staged, recoverable activation for legacy results-store migration.

This module deliberately does not stop workers. The caller must stop every
writer/reader using the active database and attest that maintenance is active.
The old database is retained as a rollback copy until an operator finalizes it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
import sqlite3
import tempfile
from typing import Any

from omegaplus_engine.data.results_migration import migrate_legacy_results
from omegaplus_engine.data.results_maintenance_lock import (
    exclusive_stage_operation,
    exclusive_journal_operation,
)


def _fsync_directory(path: Path) -> None:
    fd = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n"
    fd, raw = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(raw)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        _fsync_directory(path.parent)
    finally:
        if tmp.exists():
            tmp.unlink()


def _digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def _sidecars(path: Path) -> tuple[Path, Path]:
    return Path(str(path) + "-wal"), Path(str(path) + "-shm")


def _require_no_sidecars(path: Path) -> None:
    present = [str(item) for item in _sidecars(path) if item.exists()]
    if present:
        raise RuntimeError(
            f"database has WAL/SHM sidecars; close all connections and checkpoint first: {present}"
        )


def _seal_database(path: Path) -> None:
    """Checkpoint and switch a closed-to-other-processes DB to rollback journal mode."""
    db = sqlite3.connect(str(path), timeout=5)
    try:
        result = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if result and result[0] != 0:
            raise RuntimeError(f"database checkpoint was busy: {result}")
        mode = db.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
        if str(mode).lower() != "delete":
            raise RuntimeError(f"could not switch staged database to DELETE journal mode: {mode}")
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("database integrity check failed before activation")
    finally:
        db.close()
    _require_no_sidecars(path)
    with path.open("rb") as stream:
        os.fsync(stream.fileno())


@exclusive_stage_operation
def stage_legacy_results_migration(
    *,
    match_database: str | Path,
    scheduler_database: str | Path,
    active_database: str | Path,
    migration_id: str,
    now: Any,
) -> dict[str, Any]:
    """Create and verify a separate staged DB; never changes the active DB."""
    if not isinstance(migration_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", migration_id):
        raise ValueError("migration_id must be a safe filename token (1-80 characters)")
    active = Path(active_database).resolve()
    active.parent.mkdir(parents=True, exist_ok=True)
    stage = active.with_name(f".{active.name}.{migration_id}.staged")
    journal = active.with_name(f".{active.name}.{migration_id}.activation.json")
    if stage.exists() or journal.exists():
        raise FileExistsError("staging path or activation journal already exists")
    result = migrate_legacy_results(
        match_database=match_database,
        scheduler_database=scheduler_database,
        destination_database=stage,
        migration_id=migration_id,
        now=now,
    )
    _seal_database(stage)
    stage_digest = _digest_file(stage)
    manifest = {
        "version": 1,
        "migration_id": migration_id,
        "scheduler_database": str(Path(scheduler_database).resolve()),
        "active_database": str(active),
        "staged_database": str(stage),
        "backup_database": str(active.with_name(f"{active.name}.{migration_id}.rollback")),
        "stage_digest": stage_digest,
        "migration_source_digest": result["source_digest"],
        "status": "staged",
    }
    _atomic_json(journal, manifest)
    return {**manifest, "migration": result, "journal": str(journal)}


@exclusive_journal_operation
def activate_staged_results_migration(
    *,
    journal_path: str | Path,
    maintenance_confirmed: bool,
) -> dict[str, Any]:
    """Promote a verified staged DB with a journaled, recoverable two-rename cutover.

    maintenance_confirmed is an operator attestation, not an automated proof that
    workers are stopped. Every process using the active DB must be stopped first.
    """
    if maintenance_confirmed is not True:
        raise ValueError("explicit maintenance confirmation is required")
    journal = Path(journal_path).resolve()
    payload = json.loads(journal.read_text(encoding="utf-8"))
    active = Path(payload["active_database"])
    stage = Path(payload["staged_database"])
    backup = Path(payload["backup_database"])
    if not (active.parent == stage.parent == backup.parent == journal.parent):
        raise ValueError("active, staged, backup and journal files must share one directory")
    if payload.get("status") != "staged":
        raise RuntimeError(f"migration is not in staged state: {payload.get('status')}")
    if not stage.is_file() or _digest_file(stage) != payload["stage_digest"]:
        raise RuntimeError("staged database is missing or its digest changed")
    _require_no_sidecars(active)
    _seal_database(stage)
    if _digest_file(stage) != payload["stage_digest"]:
        raise RuntimeError("staged database changed while being sealed")
    if backup.exists():
        raise FileExistsError(f"rollback destination already exists: {backup}")
    payload["original_active_digest"] = _digest_file(active) if active.is_file() else None
    payload["status"] = "activating"
    _atomic_json(journal, payload)
    if active.exists():
        os.replace(active, backup)
        _fsync_directory(active.parent)
    payload["status"] = "backup_moved" if backup.exists() else "activating"
    _atomic_json(journal, payload)
    os.replace(stage, active)
    _fsync_directory(active.parent)
    payload["status"] = "activated"
    payload["active_digest"] = _digest_file(active)
    _atomic_json(journal, payload)
    return payload


@exclusive_journal_operation
def rollback_staged_results_activation(
    *,
    journal_path: str | Path,
    maintenance_confirmed: bool,
) -> dict[str, Any]:
    """Restore the prior DB after activation; retain the failed DB for diagnosis."""
    if maintenance_confirmed is not True:
        raise ValueError("explicit maintenance confirmation is required")
    journal = Path(journal_path).resolve()
    payload = json.loads(journal.read_text(encoding="utf-8"))
    active = Path(payload["active_database"])
    backup = Path(payload["backup_database"])
    failed = active.with_name(f"{active.name}.{payload['migration_id']}.failed")
    if payload.get("status") not in {"activated", "backup_moved", "activating"}:
        raise RuntimeError(f"migration is not in a rollback-capable state: {payload.get('status')}")
    _require_no_sidecars(active)
    if backup.exists():
        if failed.exists():
            raise FileExistsError(f"failed-database archive already exists: {failed}")
        if active.exists():
            os.replace(active, failed)
        os.replace(backup, active)
        _fsync_directory(active.parent)
    else:
        original_digest = payload.get("original_active_digest")
        if not active.is_file() or not original_digest or _digest_file(active) != original_digest:
            raise RuntimeError("verified prior database is unavailable; manual recovery required")
    payload["status"] = "rolled_back"
    payload["failed_database"] = str(failed) if failed.exists() else None
    _atomic_json(journal, payload)
    return payload


@exclusive_journal_operation
def recover_staged_results_activation(*, journal_path: str | Path) -> dict[str, Any]:
    """Classify an interrupted cutover without guessing or deleting any database."""
    journal = Path(journal_path).resolve()
    payload = json.loads(journal.read_text(encoding="utf-8"))
    active = Path(payload["active_database"])
    stage = Path(payload["staged_database"])
    backup = Path(payload["backup_database"])
    state = payload.get("status")
    original_digest = payload.get("original_active_digest")
    failed = active.with_name(f"{active.name}.{payload.get('migration_id')}.failed")
    # Rollback may have interrupted the two-rename sequence while the journal
    # still says "activated"; inspect the file layout before validating that state.
    if backup.exists() and not active.exists() and failed.exists():
        return {"status": "rollback_restore_backup_required", "backup_database": str(backup)}
    if (active.is_file() and failed.is_file() and not backup.exists()
            and original_digest and _digest_file(active) == original_digest):
        return {"status": "rollback_completed_journal_pending",
                "active_database": str(active), "failed_database": str(failed)}
    if state == "activated":
        if not active.is_file() or _digest_file(active) != payload.get("active_digest"):
            raise RuntimeError("activated database does not match journal; manual recovery required")
        return {"status": "activated", "active_database": str(active)}
    if state == "rolled_back":
        if not active.is_file() or (original_digest and _digest_file(active) != original_digest):
            raise RuntimeError("rollback journal does not match the restored database")
        return {"status": "rolled_back", "active_database": str(active)}
    if backup.exists() and not active.exists():
        # Crash after moving the old DB but before promoting the staged DB.
        return {"status": "restore_backup_required", "backup_database": str(backup)}
    if active.exists() and not stage.exists() and _digest_file(active) == payload.get("stage_digest"):
        # The staged file was promoted but the final journal update was interrupted.
        return {"status": "activation_completed_journal_pending",
                "active_database": str(active), "backup_database": str(backup) if backup.exists() else None}
    if active.exists() and stage.exists() and state in {"staged", "activating"}:
        return {"status": "staged_not_activated", "active_database": str(active)}
    if active.exists() and backup.exists() and state in {"backup_moved", "activating"}:
        return {"status": "promotion_or_rollback_review_required",
                "active_database": str(active), "backup_database": str(backup)}
    raise RuntimeError("activation state is ambiguous; preserve all files and perform manual recovery")
