"""Durable append-only lifecycle journal for worker supervisor transitions.

The journal is an audit trail, not a process manager or restart-budget recovery
mechanism. It records state transitions in SQLite so operators can inspect the
last known lifecycle state after a host restart.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
import time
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
        self._db.executescript("""
        CREATE TABLE IF NOT EXISTS worker_supervisor_runs (
            run_id TEXT PRIMARY KEY,
            owner_token TEXT NOT NULL,
            lease_expires_epoch REAL,
            max_restarts INTEGER NOT NULL CHECK(max_restarts >= 0),
            attempts INTEGER NOT NULL CHECK(attempts >= 0),
            restarts INTEGER NOT NULL CHECK(restarts >= 0),
            state TEXT NOT NULL CHECK(state IN
                ('running','failed','backoff','stopped','terminal_failure'))
        );
        """)
        self._db.commit()

    def acquire_run(
        self, *, run_id: str, owner_token: str, max_restarts: int,
        lease_seconds: float = 3600.0, now: float | None = None,
    ) -> dict[str, Any]:
        """Acquire or recover one run without resetting its restart budget."""
        if not isinstance(run_id, str) or not run_id.strip():
            raise ValueError("run_id must be non-empty")
        if not isinstance(owner_token, str) or not owner_token.strip():
            raise ValueError("owner_token must be non-empty")
        if isinstance(max_restarts, bool) or not isinstance(max_restarts, int) or max_restarts < 0:
            raise ValueError("max_restarts must be a non-negative integer")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, (int, float)) or lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        current = time.time() if now is None else float(now)
        self._db.execute("BEGIN IMMEDIATE")
        try:
            row = self._db.execute(
                "SELECT * FROM worker_supervisor_runs WHERE run_id=?", (run_id,)
            ).fetchone()
            if row is None:
                self._db.execute(
                    """INSERT INTO worker_supervisor_runs
                    (run_id,owner_token,lease_expires_epoch,max_restarts,attempts,restarts,state)
                    VALUES(?,?,?,?,0,0,'running')""",
                    (run_id, owner_token, current + lease_seconds, max_restarts),
                )
                attempts, restarts = 0, 0
            else:
                if row["max_restarts"] != max_restarts:
                    raise ValueError("restart policy cannot change during a run")
                if row["state"] in {"stopped", "terminal_failure"}:
                    raise RuntimeError(f"run is already {row['state']}; create a new run_id")
                if row["lease_expires_epoch"] is not None and row["lease_expires_epoch"] > current:
                    raise RuntimeError("run is already leased by another supervisor")
                attempts, restarts = row["attempts"], row["restarts"]
                # Reclaiming a run last observed in running/failed state means
                # its prior process died before completing the transition.
                if row["state"] in {"running", "failed"}:
                    restarts += 1
                if restarts > max_restarts:
                    self._db.execute(
                        """UPDATE worker_supervisor_runs SET state='terminal_failure',
                        restarts=?,lease_expires_epoch=NULL WHERE run_id=?""",
                        (restarts, run_id),
                    )
                    self._db.commit()
                    raise RuntimeError("recovered run exhausted its restart budget")
                self._db.execute(
                    """UPDATE worker_supervisor_runs SET owner_token=?,
                    lease_expires_epoch=?,restarts=? WHERE run_id=?""",
                    (owner_token, current + lease_seconds, restarts, run_id),
                )
            self._db.commit()
            return {"run_id": run_id, "attempts": attempts, "restarts": restarts}
        except Exception:
            self._db.rollback()
            raise

    def renew_lease(
        self, *, run_id: str, owner_token: str,
        lease_seconds: float = 3600.0, now: float | None = None,
    ) -> float:
        """Extend a live run lease; an expired or transferred lease cannot revive."""
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, (int, float)) or lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        current = time.time() if now is None else float(now)
        expiry = current + float(lease_seconds)
        cursor = self._db.execute(
            """UPDATE worker_supervisor_runs SET lease_expires_epoch=?
            WHERE run_id=? AND owner_token=? AND lease_expires_epoch>? 
            AND state NOT IN ('stopped','terminal_failure')""",
            (expiry, run_id, owner_token, current),
        )
        self._db.commit()
        if cursor.rowcount != 1:
            raise RuntimeError("supervisor run lease is lost or expired")
        return expiry

    def transition_run(
        self, *, run_id: str, owner_token: str, state: str,
        attempts: int, restarts: int, lease_seconds: float = 3600.0,
        now: float | None = None,
    ) -> None:
        """Persist budget and lifecycle state with owner-token compare-and-swap."""
        if state not in self._STATES:
            raise ValueError("unsupported lifecycle state")
        if attempts < 0 or restarts < 0 or restarts > attempts:
            raise ValueError("invalid attempt or restart counters")
        current = time.time() if now is None else float(now)
        expiry = None if state in {"stopped", "terminal_failure"} else current + lease_seconds
        cursor = self._db.execute(
            """UPDATE worker_supervisor_runs SET state=?,attempts=?,restarts=?,
            lease_expires_epoch=? WHERE run_id=? AND owner_token=?""",
            (state, attempts, restarts, expiry, run_id, owner_token),
        )
        self._db.commit()
        if cursor.rowcount != 1:
            raise RuntimeError("supervisor run lease was lost")

    def transition_with_event(
        self, *, run_id: str, owner_token: str, snapshot: dict[str, Any],
        lease_seconds: float = 3600.0, now: float | None = None,
    ) -> dict[str, int]:
        """Atomically append the audit event and advance recoverable run state."""
        if not isinstance(snapshot, dict):
            raise ValueError("snapshot must be a dictionary")
        state = snapshot.get("state")
        attempt, restarts = snapshot.get("attempt"), snapshot.get("restarts")
        if state not in self._STATES:
            raise ValueError("unsupported lifecycle state")
        if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
            raise ValueError("attempt must be a positive integer")
        if isinstance(restarts, bool) or not isinstance(restarts, int) or restarts < 0:
            raise ValueError("restarts must be a non-negative integer")
        details = {key: snapshot[key] for key in ("error", "delay_seconds") if key in snapshot}
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, (int, float)) or lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        details_json = json.dumps(details, sort_keys=True, separators=(",", ":"), allow_nan=False)
        occurred = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        current = time.time() if now is None else float(now)
        expiry = None if state in {"stopped", "terminal_failure"} else current + lease_seconds
        self._db.execute("BEGIN IMMEDIATE")
        try:
            existing = self._db.execute(
                "SELECT attempts,restarts,lease_expires_epoch FROM worker_supervisor_runs "
                "WHERE run_id=? AND owner_token=?", (run_id, owner_token)
            ).fetchone()
            if existing is None or (existing["lease_expires_epoch"] is not None
                                     and existing["lease_expires_epoch"] <= current):
                raise RuntimeError("supervisor run lease was lost or expired")
            if attempt < existing["attempts"] or restarts < existing["restarts"]:
                raise ValueError("attempt and restart counters cannot decrease")
            if restarts > attempt:
                raise ValueError("restarts cannot exceed attempts")
            cursor = self._db.execute(
                """INSERT INTO worker_lifecycle_events
                (occurred_at_utc,state,attempt,restarts,details_json) VALUES(?,?,?,?,?)""",
                (occurred, state, attempt, restarts, details_json),
            )
            updated = self._db.execute(
                """UPDATE worker_supervisor_runs SET state=?,attempts=?,restarts=?,
                lease_expires_epoch=? WHERE run_id=? AND owner_token=?""",
                (state, attempt, restarts, expiry, run_id, owner_token),
            )
            if updated.rowcount != 1:
                raise RuntimeError("supervisor run lease was lost")
            self._db.commit()
            return {"sequence": int(cursor.lastrowid)}
        except Exception:
            self._db.rollback()
            raise

    def run_state(self, run_id: str) -> dict[str, Any] | None:
        row = self._db.execute(
            "SELECT run_id,max_restarts,attempts,restarts,state,lease_expires_epoch "
            "FROM worker_supervisor_runs WHERE run_id=?", (run_id,)
        ).fetchone()
        return dict(row) if row is not None else None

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
