"""Single-host SQLite mutex for preventing overlapping scheduler cycles.

This lock is intentionally a held SQLite write transaction, not a time-based
lease: process termination releases it automatically and stale owners cannot
outlive it. The database must live on a private local filesystem. SQLite locking
is not a distributed/multi-host coordination mechanism.
"""
from __future__ import annotations

from pathlib import Path
import os
import sqlite3
import threading


class SchedulerLeaseBusy(RuntimeError):
    """Raised when another scheduler process currently owns the cycle lock."""


class SchedulerCycleLock:
    """Non-blocking process-wide mutex backed by a dedicated SQLite database."""

    def __init__(self, database_path: str | Path) -> None:
        self.path = Path(database_path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._guard = threading.RLock()
        self._connection: sqlite3.Connection | None = None
        try:
            os.chmod(self.path.parent, 0o700)
        except OSError:
            pass
        connection = sqlite3.connect(str(self.path), timeout=0, isolation_level=None)
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=FULL")
            connection.execute(
                """CREATE TABLE IF NOT EXISTS scheduler_lock_identity (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    purpose TEXT NOT NULL
                )"""
            )
            connection.execute(
                "INSERT OR IGNORE INTO scheduler_lock_identity(singleton,purpose) VALUES(1,?)",
                ("omegaplus_tenant_scheduler_cycle",),
            )
        finally:
            connection.close()
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def try_acquire(self) -> bool:
        """Acquire immediately; return False rather than waiting behind another runner."""
        with self._guard:
            if self._connection is not None:
                raise RuntimeError("this lock instance already owns the scheduler cycle")
            connection = sqlite3.connect(str(self.path), timeout=0, isolation_level=None)
            connection.execute("PRAGMA busy_timeout=0")
            try:
                connection.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                connection.close()
                if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                    return False
                raise
            self._connection = connection
            return True

    def release(self) -> None:
        """Release only the transaction held by this lock instance."""
        with self._guard:
            connection = self._connection
            if connection is None:
                return
            self._connection = None
            try:
                connection.execute("ROLLBACK")
            finally:
                connection.close()

    @property
    def is_held(self) -> bool:
        with self._guard:
            return self._connection is not None
