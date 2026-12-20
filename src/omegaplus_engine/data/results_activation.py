"""Crash-recoverable same-filesystem activation journal for results SQLite cutover.

This module is deliberately a low-level primitive. It does not establish worker
quiescence, supervisor authority, maintenance ownership, or production readiness;
callers must prove those prerequisites before preparing an activation.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
from typing import Literal

ActivationState = Literal["prepared", "activated", "finalized", "rolled_back"]
_SCHEMA_VERSION = 2


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _validate_database(path: Path, *, allow_wal: bool = False) -> None:
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"database is missing or is a symlink: {path}")
    if not allow_wal and (
        Path(str(path) + "-wal").exists() or Path(str(path) + "-shm").exists()
    ):
        raise ValueError(f"database has WAL/SHM sidecars; checkpoint and close it first: {path}")
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=10)
    try:
        result = db.execute("PRAGMA integrity_check").fetchone()
        if result is None or result[0] != "ok":
            raise ValueError(f"SQLite integrity check failed for {path}")
        fk = db.execute("PRAGMA foreign_key_check").fetchall()
        if fk:
            raise ValueError(f"SQLite foreign-key check failed for {path}")
    finally:
        db.close()


def _same_directory(paths: tuple[Path, ...]) -> None:
    parents = {path.parent.resolve() for path in paths}
    if len(parents) != 1:
        raise ValueError("active, candidate, backup and journal must share one directory")

def _write_activation_identity(path: Path, *, generation: int, migration_id: str) -> None:
    """Embed a durable cutover identity that survives ordinary runtime writes."""
    db = sqlite3.connect(path, timeout=10)
    try:
        db.execute(
            """CREATE TABLE omegaplus_activation_identity (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                schema_version INTEGER NOT NULL,
                generation INTEGER NOT NULL,
                migration_id TEXT NOT NULL
            )"""
        )
        db.execute(
            "INSERT INTO omegaplus_activation_identity VALUES (1, ?, ?, ?)",
            (_SCHEMA_VERSION, generation, migration_id),
        )
        # The identity is the stable recovery anchor after normal SQLite writes.
        # Prevent accidental application-level mutation or deletion of that anchor.
        db.executescript(
            """
            CREATE TRIGGER omegaplus_activation_identity_no_update
            BEFORE UPDATE ON omegaplus_activation_identity
            BEGIN
                SELECT RAISE(ABORT, 'activation identity is immutable');
            END;
            CREATE TRIGGER omegaplus_activation_identity_no_delete
            BEFORE DELETE ON omegaplus_activation_identity
            BEGIN
                SELECT RAISE(ABORT, 'activation identity is immutable');
            END;
            """
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _has_activation_identity(path: Path, record: "ActivationRecord") -> bool:
    """Check stable activation identity without hashing mutable SQLite pages."""
    if not path.is_file() or path.is_symlink():
        return False
    try:
        db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=10)
        try:
            row = db.execute(
                "SELECT schema_version, generation, migration_id "
                "FROM omegaplus_activation_identity WHERE singleton=1"
            ).fetchone()
        finally:
            db.close()
    except sqlite3.Error:
        return False
    return row == (_SCHEMA_VERSION, record.generation, record.migration_id)



@dataclass(frozen=True, slots=True)
class ActivationRecord:
    schema_version: int
    generation: int
    migration_id: str
    state: ActivationState
    active_path: str
    candidate_path: str
    backup_path: str
    prior_sha256: str
    candidate_sha256: str


class ResultsActivationJournal:
    """Durable journal and recovery operations for one SQLite path cutover."""

    def __init__(self, journal_path: str | Path) -> None:
        self.path = Path(journal_path).absolute()
        if self.path.is_symlink():
            raise ValueError("activation journal must not be a symlink")

    def _read(self) -> ActivationRecord:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("activation journal must contain an object")
            expected = set(ActivationRecord.__dataclass_fields__)
            if set(raw) != expected:
                raise ValueError("activation journal fields do not match the supported schema")
            record = ActivationRecord(**raw)
        except (OSError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("activation journal is missing or malformed") from exc
        if (isinstance(record.schema_version, bool) or not isinstance(record.schema_version, int)
                or record.schema_version != _SCHEMA_VERSION
                or isinstance(record.generation, bool) or not isinstance(record.generation, int)
                or record.generation < 1
                or not isinstance(record.migration_id, str) or not record.migration_id.strip()
                or record.state not in ("prepared", "activated", "finalized", "rolled_back")
                or any(not isinstance(value, str) or len(value) != 64
                       or any(ch not in "0123456789abcdef" for ch in value)
                       for value in (record.prior_sha256, record.candidate_sha256))
                or any(not isinstance(value, str) or not value
                       for value in (record.active_path, record.candidate_path, record.backup_path))):
            raise ValueError("activation journal values are invalid")
        return record

    def _write(self, record: ActivationRecord) -> None:
        encoded = json.dumps(
            asdict(record), sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        _atomic_write(self.path, encoded)

    def prepare(
        self,
        *,
        active_path: str | Path,
        candidate_path: str | Path,
        backup_path: str | Path,
        generation: int,
        migration_id: str,
    ) -> ActivationRecord:
        active = Path(active_path).absolute()
        candidate = Path(candidate_path).absolute()
        backup = Path(backup_path).absolute()
        _same_directory((active, candidate, backup, self.path))
        if (len({active, candidate, backup, self.path}) != 4
                or isinstance(generation, bool) or not isinstance(generation, int)
                or generation < 1 or not isinstance(migration_id, str)
                or not migration_id.strip()):
            raise ValueError("activation identity or paths are invalid")
        if self.path.exists():
            raise FileExistsError("activation journal already exists; recover it first")
        _validate_database(active)
        _validate_database(candidate)
        if backup.exists() or backup.is_symlink():
            raise FileExistsError("backup path already exists")
        prior_digest = _sha256(active)
        # Embed stable identity before taking the immutable activation-time digest.
        # This identity survives ordinary runtime writes after explicit finalization.
        _write_activation_identity(
            candidate, generation=generation, migration_id=migration_id.strip()
        )
        _validate_database(candidate)
        candidate_digest = _sha256(candidate)
        temporary = backup.with_name(f".{backup.name}.copying")
        if temporary.exists():
            raise FileExistsError("stale backup temporary exists; manual review required")
        try:
            shutil.copyfile(active, temporary)
            with temporary.open("rb") as stream:
                os.fsync(stream.fileno())
            if _sha256(temporary) != prior_digest:
                raise RuntimeError("backup copy digest does not match active database")
            os.replace(temporary, backup)
            _fsync_directory(backup.parent)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        record = ActivationRecord(
            schema_version=_SCHEMA_VERSION,
            generation=generation,
            migration_id=migration_id.strip(),
            state="prepared",
            active_path=str(active),
            candidate_path=str(candidate),
            backup_path=str(backup),
            prior_sha256=prior_digest,
            candidate_sha256=candidate_digest,
        )
        self._write(record)
        return record

    def recover(self) -> ActivationRecord:
        record = self._read()
        active, candidate, backup = map(
            Path, (record.active_path, record.candidate_path, record.backup_path)
        )
        _same_directory((active, candidate, backup, self.path))
        backup_ok = backup.is_file() and _sha256(backup) == record.prior_sha256
        active_digest = _sha256(active) if active.is_file() else None
        candidate_digest = _sha256(candidate) if candidate.is_file() else None

        if record.state == "prepared":
            if active_digest == record.prior_sha256 and backup_ok and candidate.is_file() and candidate_digest != record.candidate_sha256:
                raise RuntimeError("candidate changed after activation preparation")
            if active_digest == record.prior_sha256 and candidate_digest == record.candidate_sha256 and backup_ok:
                return record
            if active_digest == record.candidate_sha256 and candidate_digest is None and backup_ok:
                updated = ActivationRecord(**{**asdict(record), "state": "activated"})
                self._write(updated)
                return updated
            if active_digest is None and candidate_digest == record.candidate_sha256 and backup_ok:
                self._restore_backup(active, backup, record.prior_sha256)
                updated = ActivationRecord(**{**asdict(record), "state": "rolled_back"})
                self._write(updated)
                return updated
            raise RuntimeError("ambiguous prepared activation state; refusing automatic recovery")

        if record.state == "activated" and active_digest == record.prior_sha256 and backup_ok:
            # Rollback may have durably replaced the active file immediately
            # before a process crash prevented the journal state update.
            updated = ActivationRecord(**{**asdict(record), "state": "rolled_back"})
            self._write(updated)
            return updated
        if record.state == "activated":
            if active_digest != record.candidate_sha256 or not backup_ok:
                raise RuntimeError("activation journal and database digests disagree")
            if not _has_activation_identity(active, record):
                raise RuntimeError("activated database identity does not match journal")
            return record

        if record.state == "finalized":
            if not backup_ok or not _has_activation_identity(active, record):
                raise RuntimeError("finalized database identity or preserved backup is invalid")
            # Runtime page ingestion uses WAL. Read-only checks must include
            # committed WAL frames rather than reject healthy sidecars.
            _validate_database(active, allow_wal=True)
            return record

        if record.state == "rolled_back":
            if active_digest != record.prior_sha256 or not backup_ok:
                raise RuntimeError("rolled-back database and backup digests disagree")
            return record

        raise RuntimeError("unsupported activation state")

    def activate(self) -> ActivationRecord:
        record = self.recover()
        if record.state != "prepared":
            raise RuntimeError("only a verified prepared activation can be activated")
        active, candidate = Path(record.active_path), Path(record.candidate_path)
        _validate_database(candidate)
        if _sha256(candidate) != record.candidate_sha256:
            raise RuntimeError("candidate changed after activation preparation")
        if _sha256(active) != record.prior_sha256:
            raise RuntimeError("active database changed after activation preparation")
        os.replace(candidate, active)
        _fsync_directory(active.parent)
        updated = ActivationRecord(**{**asdict(record), "state": "activated"})
        self._write(updated)
        return updated

    def finalize(self) -> ActivationRecord:
        """Make the cutover permanent before workers accept mutable runtime writes."""
        record = self.recover()
        if record.state != "activated":
            raise RuntimeError("only a verified activated database can be finalized")
        active = Path(record.active_path)
        if _sha256(active) != record.candidate_sha256:
            raise RuntimeError("active database changed before activation finalization")
        if not _has_activation_identity(active, record):
            raise RuntimeError("active database identity does not match journal")
        _validate_database(active)
        updated = ActivationRecord(**{**asdict(record), "state": "finalized"})
        self._write(updated)
        return updated

    def rollback(self) -> ActivationRecord:
        record = self.recover()
        if record.state != "activated":
            raise RuntimeError("only an activated, not finalized, database can be rolled back")
        active, backup = Path(record.active_path), Path(record.backup_path)
        if _sha256(active) != record.candidate_sha256:
            raise RuntimeError("active database no longer matches the activated candidate")
        self._restore_backup(active, backup, record.prior_sha256)
        updated = ActivationRecord(**{**asdict(record), "state": "rolled_back"})
        self._write(updated)
        return updated

    @staticmethod
    def _restore_backup(active: Path, backup: Path, expected_digest: str) -> None:
        if not backup.is_file() or _sha256(backup) != expected_digest:
            raise RuntimeError("known-good backup is missing or has changed")
        temporary = active.with_name(f".{active.name}.restoring")
        try:
            if temporary.exists():
                # Resume an interrupted restore only when the leftover file is
                # byte-identical to the preserved backup and passes SQLite checks.
                if _sha256(temporary) != expected_digest:
                    raise FileExistsError("stale restore temporary differs from backup")
                _validate_database(temporary)
            else:
                shutil.copyfile(backup, temporary)
                with temporary.open("rb") as stream:
                    os.fsync(stream.fileno())
            if _sha256(temporary) != expected_digest:
                raise RuntimeError("restored database digest mismatch")
            os.replace(temporary, active)
            _fsync_directory(active.parent)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        _validate_database(active)
