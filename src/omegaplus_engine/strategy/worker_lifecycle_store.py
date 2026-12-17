"""Durable append-only lifecycle journal for worker supervisor transitions.

The journal is an audit trail, not a process manager or restart-budget recovery
mechanism. It records state transitions in SQLite so operators can inspect the
last known lifecycle state after a host restart.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any


class SQLiteWorkerLifecycleStore:
    """Persist minimal, append-only worker lifecycle events."""

    _STATES = {"running", "failed", "backoff", "stopped", "terminal_failure"}

    def __init__(self, database: str = ":memory:", *, busy_timeout_ms: int = 5000) -> None:
        if not isinstance(database, str) or not database.strip():
            raise ValueError("database must be a non-empty path")
        if isinstance(busy_timeout_ms, bool) or not isinstance(busy_timeout_ms, int) or busy_timeout_ms <= 0:
            raise ValueError("busy_timeout_ms must be a positive integer")
        self._db = sqlite3.connect(database, timeout=busy_timeout_ms / 1000)
        self._db.row_factory = sqlite3.Row
        self._db.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
        if database != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
            self._db.execute("PRAGMA synchronous = FULL")
        self._db.executescript("""
        CREATE TABLE IF NOT EXISTS worker_lifecycle_events (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT,
            occurred_at_utc TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN
                ('running','failed','backoff','stopped','terminal_failure')),
            attempt INTEGER NOT NULL CHECK(attempt >= 1),
            restarts INTEGER NOT NULL CHECK(restarts >= 0),
            details_json TEXT NOT NULL
        );
        CREATE TRIGGER IF NOT EXISTS worker_lifecycle_no_update
        BEFORE UPDATE ON worker_lifecycle_events BEGIN
            SELECT RAISE(ABORT, 'worker lifecycle journal is append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS worker_lifecycle_no_delete
        BEFORE DELETE ON worker_lifecycle_events BEGIN
            SELECT RAISE(ABORT, 'worker lifecycle journal is append-only');
        END;
        """)
        self._db.commit()

    def record(self, snapshot: dict[str, Any]) -> dict[str, int]:
        if not isinstance(snapshot, dict):
            raise ValueError("snapshot must be a dictionary")
        state = snapshot.get("state")
        if state not in self._STATES:
            raise ValueError("unsupported lifecycle state")
        attempt = snapshot.get("attempt")
        restarts = snapshot.get("restarts")
        if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
            raise ValueError("attempt must be a positive integer")
        if isinstance(restarts, bool) or not isinstance(restarts, int) or restarts < 0:
            raise ValueError("restarts must be a non-negative integer")
        # Persist only bounded diagnostic fields, never arbitrary worker results.
        details = {
            key: snapshot[key]
            for key in ("error", "delay_seconds")
            if key in snapshot
        }
        details_json = json.dumps(details, sort_keys=True, separators=(",", ":"), allow_nan=False)
        occurred = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        cursor = self._db.execute(
            """INSERT INTO worker_lifecycle_events
            (occurred_at_utc,state,attempt,restarts,details_json) VALUES(?,?,?,?,?)""",
            (occurred, state, attempt, restarts, details_json),
        )
        self._db.commit()
        return {"sequence": int(cursor.lastrowid)}

    def list_events(self, *, limit: int = 100) -> list[dict[str, Any]]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10000:
            raise ValueError("limit must be an integer between 1 and 10000")
        rows = self._db.execute(
            """SELECT sequence,occurred_at_utc,state,attempt,restarts,details_json
            FROM worker_lifecycle_events ORDER BY sequence DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        return [
            {
                "sequence": row["sequence"],
                "occurred_at_utc": row["occurred_at_utc"],
                "state": row["state"],
                "attempt": row["attempt"],
                "restarts": row["restarts"],
                "details": json.loads(row["details_json"]),
            }
            for row in reversed(rows)
        ]

    def latest(self) -> dict[str, Any] | None:
        events = self.list_events(limit=1)
        return events[-1] if events else None

    def close(self) -> None:
        self._db.close()
