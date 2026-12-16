"""Configured lifecycle and readiness checks for the canonical fixture database.

This module deliberately supports local SQLite only. It does not select a
hosting vendor, create credentials, or expose database paths in health output.
"""
from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass
import os
from pathlib import Path
import sqlite3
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
    """Own a FixtureStore connection and expose a non-sensitive readiness probe."""

    def __init__(self, settings: FixtureDatabaseSettings) -> None:
        self.settings = settings
        self.store: FixtureStore | None = None

    def open(self) -> FixtureStore:
        if self.store is not None:
            raise RuntimeError("fixture database is already open")
        path = self.settings.database_path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.is_dir():
                raise ValueError("database_path must not be a directory")
            store = FixtureStore(
                path, trusted_source_ids=self.settings.trusted_source_ids
            )
            self._initialize_schema_version(path)
        except (OSError, sqlite3.Error, ValueError, RuntimeError):
            if "store" in locals():
                store.close()
            raise
        self.store = store
        return store

    @staticmethod
    def _initialize_schema_version(path: Path) -> None:
        """Stamp the existing APP-31 schema and reject unknown future versions."""
        connection = sqlite3.connect(str(path), timeout=5)
        try:
            connection.execute("BEGIN IMMEDIATE")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > _SCHEMA_VERSION:
                raise RuntimeError(
                    f"database schema version {version} is newer than supported "
                    f"version {_SCHEMA_VERSION}"
                )
            if version == 0:
                connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def health(self) -> dict[str, object]:
        """Return readiness and counts, never the configured filesystem path."""
        if self.store is None:
            return {"status": "not_ready", "schema_version": None}
        try:
            summary = self.store.summary()
            with sqlite3.connect(str(self.settings.database_path), timeout=2) as probe:
                probe.execute("SELECT 1").fetchone()
                version = probe.execute("PRAGMA user_version").fetchone()[0]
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
