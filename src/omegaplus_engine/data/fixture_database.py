"""Configured lifecycle, schema guards and recovery for the canonical fixture DB.

This module deliberately supports local SQLite only. It does not select a
hosting vendor, create credentials, or expose database paths in health output.
"""
from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import Mapping

from omegaplus_engine.data.fixture_store import FixtureStore

_ENV_PATH = "OMEGAPLUS_DATABASE_PATH"
_ENV_TRUSTED_SOURCES = "OMEGAPLUS_TRUSTED_FIXTURE_SOURCE_IDS"
_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class FixtureDatabaseSettings:
    """Non-secret SQLite configuration for a persistent fixture store."""

    database_path: Path
    trusted_source_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        path_text = str(self.database_path).strip()
        if not path_text or path_text == ":memory:" or path_text.startswith("file:"):
            raise ValueError("database_path must be a persistent filesystem path")
        if not self.database_path.name:
            raise ValueError("database_path must identify a file")
        normalized = tuple(item.strip() for item in self.trusted_source_ids)
        if any(not item for item in normalized):
            raise ValueError("trusted source IDs must be non-empty")
        if len(normalized) != len(set(normalized)):
            raise ValueError("trusted source IDs must be unique")
        object.__setattr__(self, "database_path", Path(path_text).expanduser())
        object.__setattr__(self, "trusted_source_ids", normalized)

    @classmethod
    def from_env(
        cls, environ: Mapping[str, str] | None = None
    ) -> "FixtureDatabaseSettings":
        """Load settings without logging or returning environment contents."""
        import os

        values = os.environ if environ is None else environ
        raw_path = values.get(_ENV_PATH, "var/omegaplus/fixtures.sqlite3").strip()
        if not raw_path:
            raise ValueError(f"{_ENV_PATH} cannot be empty")
        trusted = tuple(
            item.strip()
            for item in values.get(_ENV_TRUSTED_SOURCES, "").split(",")
            if item.strip()
        )
        return cls(Path(raw_path).expanduser(), trusted)


class FixtureDatabase(AbstractContextManager["FixtureDatabase"]):
    """Own a FixtureStore connection and expose safe backup/restore operations."""

    def __init__(self, settings: FixtureDatabaseSettings) -> None:
        self.settings = settings
        self.store: FixtureStore | None = None

    @staticmethod
    def _schema_version(path: Path, *, read_only: bool = False) -> int:
        if read_only:
            connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
        else:
            connection = sqlite3.connect(str(path), timeout=5)
        try:
            return int(connection.execute("PRAGMA user_version").fetchone()[0])
        finally:
            connection.close()

    @staticmethod
    def _assert_supported_database(path: Path) -> int:
        """Read the version before FixtureStore can create or alter any schema."""
        if not path.is_file():
            return 0
        version = FixtureDatabase._schema_version(path, read_only=True)
        if version > _SCHEMA_VERSION:
            raise RuntimeError(
                f"database schema version {version} is newer than supported "
                f"version {_SCHEMA_VERSION}"
            )
        return version

    @staticmethod
    def _validate_database_file(path: Path) -> None:
        connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        finally:
            connection.close()
        if integrity != "ok":
            raise RuntimeError("database integrity check failed")
        if version != _SCHEMA_VERSION:
            raise RuntimeError("database backup has an unsupported schema version")

    @staticmethod
    def _backup_to_temporary(source: Path, temporary: Path) -> None:
        source_connection = sqlite3.connect(str(source), timeout=10)
        destination_connection = sqlite3.connect(str(temporary), timeout=10)
        try:
            source_connection.backup(destination_connection)
        finally:
            destination_connection.close()
            source_connection.close()

    def open(self) -> FixtureStore:
        if self.store is not None:
            raise RuntimeError("fixture database is already open")
        path = self.settings.database_path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.is_dir():
                raise ValueError("database_path must not be a directory")
            self._assert_supported_database(path)
            store = FixtureStore(path, trusted_source_ids=self.settings.trusted_source_ids)
            self._initialize_schema_version(path)
        except (OSError, sqlite3.Error, ValueError, RuntimeError):
            if "store" in locals():
                store.close()
            raise
        self.store = store
        return store

    @staticmethod
    def _initialize_schema_version(path: Path) -> None:
        """Stamp the existing APP-31 schema after the read-only version preflight."""
        connection = sqlite3.connect(str(path), timeout=5)
        try:
            connection.execute("BEGIN IMMEDIATE")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version > _SCHEMA_VERSION:
                raise RuntimeError("database schema version changed during startup")
            if version == 0:
                connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def backup_to(self, destination: str | Path) -> Path:
        """Create a consistent, integrity-checked backup without overwriting files.

        SQLite's online backup API includes committed WAL content. A temporary
        file is validated before an atomic no-overwrite link publishes it.
        """
        source = self.settings.database_path
        target = Path(destination).expanduser().resolve()
        if target == source.resolve():
            raise ValueError("backup destination must differ from the database path")
        if not source.is_file() or self.store is None:
            raise RuntimeError("database must be open before creating a backup")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise FileExistsError("backup destination already exists")
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            self._backup_to_temporary(source, temporary)
            self._validate_database_file(temporary)
            try:
                os.link(temporary, target)
            except FileExistsError:
                raise FileExistsError("backup destination already exists") from None
            return target
        finally:
            temporary.unlink(missing_ok=True)

    def restore_from(self, backup: str | Path) -> None:
        """Atomically restore a validated backup while this database is closed.

        The existing database is replaced only after a complete SQLite backup
        copy passes integrity and schema-version checks. Existing WAL/SHM
        sidecars are rejected rather than risking replay against replaced data.
        """
        if self.store is not None:
            raise RuntimeError("close the database before restoring")
        source = Path(backup).expanduser().resolve()
        target = self.settings.database_path.resolve()
        if source == target:
            raise ValueError("restore source must differ from the database path")
        if not source.is_file():
            raise FileNotFoundError("restore backup does not exist")
        self._validate_database_file(source)
        if Path(str(target) + "-wal").exists() or Path(str(target) + "-shm").exists():
            raise RuntimeError("database sidecar files exist; safe restore is blocked")
        target.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".restore", dir=target.parent
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            self._backup_to_temporary(source, temporary)
            self._validate_database_file(temporary)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

    def health(self) -> dict[str, object]:
        """Return readiness and counts, never the configured filesystem path."""
        if self.store is None:
            return {"status": "not_ready", "schema_version": None}
        try:
            summary = self.store.summary()
            version = self._schema_version(self.settings.database_path)
            if version != _SCHEMA_VERSION:
                return {
                    "status": "not_ready",
                    "schema_version": version,
                    "reason": "unsupported_schema_version",
                }
            return {
                "status": "ready",
                "schema_version": version,
                "observations": summary["observations"],
                "fixtures": summary["fixtures"],
            }
        except (OSError, sqlite3.Error, RuntimeError):
            return {"status": "not_ready", "schema_version": None}

    def close(self) -> None:
        if self.store is not None:
            self.store.close()
            self.store = None

    def __enter__(self) -> "FixtureDatabase":
        self.open()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()
