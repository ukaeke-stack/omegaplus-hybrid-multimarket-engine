"""Ordered, transactional schema migrations for the canonical fixture database.

The APP-31 schema is migration 1's baseline. Future schema changes must add
explicit numbered migrations; the runner rejects gaps and newer schemas.
"""
from __future__ import annotations

from dataclasses import dataclass
import sqlite3
from typing import Callable


@dataclass(frozen=True)
class Migration:
    """One ordered schema transition."""

    version: int
    name: str
    apply: Callable[[sqlite3.Connection], None]


def _baseline(connection: sqlite3.Connection) -> None:
    """Validate the APP-31 tables created by FixtureStore before stamping v1."""
    required = {
        "fixture_observations",
            }
    present = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    missing = required - present
    if missing:
        raise RuntimeError(
            "fixture database baseline is incomplete: " + ", ".join(sorted(missing))
        )


MIGRATIONS: tuple[Migration, ...] = (
    Migration(1, "app31_fixture_store_baseline", _baseline),
)


def apply_migrations(
    connection: sqlite3.Connection,
    migrations: tuple[Migration, ...] = MIGRATIONS,
) -> int:
    """Apply all pending migrations atomically and return the resulting version.

    The caller owns the connection. The runner owns one IMMEDIATE transaction,
    including schema changes and user_version updates.
    """
    for migration in migrations:
        if (
            isinstance(migration.version, bool)
            or not isinstance(migration.version, int)
            or migration.version < 1
        ):
            raise RuntimeError("schema migration versions must be positive integers")
        if not isinstance(migration.name, str) or not migration.name.strip():
            raise RuntimeError("schema migration names must be non-empty strings")
        if not callable(migration.apply):
            raise RuntimeError("schema migration apply operation must be callable")

    versions = [migration.version for migration in migrations]
    if versions != list(range(1, len(versions) + 1)):
        raise RuntimeError("schema migrations must be contiguous and start at version 1")
    if len({migration.name for migration in migrations}) != len(migrations):
        raise RuntimeError("schema migration names must be unique")

    current = int(connection.execute("PRAGMA user_version").fetchone()[0])
    latest = len(migrations)
    if current > latest:
        raise RuntimeError(
            f"database schema version {current} is newer than supported version {latest}"
        )
    if current == latest:
        return current

    connection.execute("BEGIN IMMEDIATE")
    try:
        # Re-read after acquiring the write lock to avoid racing another starter.
        current = int(connection.execute("PRAGMA user_version").fetchone()[0])
        if current > latest:
            raise RuntimeError(
                f"database schema version {current} is newer than supported version {latest}"
            )
        for migration in migrations:
            if migration.version <= current:
                continue
            migration.apply(connection)
            connection.execute(f"PRAGMA user_version = {migration.version}")
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return latest
