"""Durable, lease-based run ledger for provider ingestion workers.

This module coordinates work; it does not fetch provider data or grant source
permissions. Callers must enforce the source registry and licence policy before
enqueueing a run.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import secrets
import sqlite3
import threading
from typing import Any


@dataclass(frozen=True, slots=True)
class IngestionRun:
    run_id: str
    source_id: str
    idempotency_key: str
    status: str
    attempt_count: int
    max_attempts: int
    next_attempt_at: datetime
    lease_owner: str | None
    lease_expires_at: datetime | None
    last_error: str | None
    result: dict[str, Any] | None


@dataclass(frozen=True, slots=True)
class IngestionClaim:
    run: IngestionRun
    lease_token: str


def _utc(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _stamp(value: datetime) -> str:
    return _utc(value, "timestamp").isoformat(timespec="microseconds").replace("+00:00", "Z")


def _parse(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


class ProviderIngestionLedger:
    """SQLite-backed idempotent queue with atomic claims and expiring leases.

    Use a durable filesystem path in workers. A single instance serializes its
    own operations; SQLite transactions serialize competing processes.
    """

    def __init__(self, database: str | Path, *, timeout_seconds: float = 10.0) -> None:
        self.database = str(database)
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(
            self.database, timeout=timeout_seconds, isolation_level=None,
            check_same_thread=False,
        )
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute(f"PRAGMA busy_timeout = {int(timeout_seconds * 1000)}")
        if self.database != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
            self._db.execute("PRAGMA synchronous = FULL")
        self._initialize()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self) -> "ProviderIngestionLedger":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _initialize(self) -> None:
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS ingestion_runs (
                run_id TEXT PRIMARY KEY,
                source_id TEXT NOT NULL,
                idempotency_key TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL CHECK (status IN
                    ('queued', 'running', 'retry_wait', 'succeeded', 'failed')),
                attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
                max_attempts INTEGER NOT NULL CHECK (max_attempts >= 1),
                next_attempt_at TEXT NOT NULL,
                lease_owner TEXT,
                lease_token TEXT,
                lease_expires_at TEXT,
                last_error TEXT,
                result_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                CHECK (
                    (status = 'running' AND lease_owner IS NOT NULL
                     AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL)
                    OR
                    (status <> 'running' AND lease_owner IS NULL
                     AND lease_token IS NULL AND lease_expires_at IS NULL)
                )
            );
            CREATE INDEX IF NOT EXISTS idx_ingestion_due
                ON ingestion_runs(status, next_attempt_at, created_at);
            CREATE TABLE IF NOT EXISTS ingestion_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL REFERENCES ingestion_runs(run_id),
                attempt INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                details_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_ingestion_events_run
                ON ingestion_events(run_id, event_id);
            CREATE TRIGGER IF NOT EXISTS ingestion_events_no_update
                BEFORE UPDATE ON ingestion_events
                BEGIN SELECT RAISE(ABORT, 'ingestion events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ingestion_events_no_delete
                BEFORE DELETE ON ingestion_events
                BEGIN SELECT RAISE(ABORT, 'ingestion events are append-only'); END;
        """)

    def _event(
        self, run_id: str, attempt: int, event_type: str,
        now: datetime, details: dict[str, Any] | None = None,
    ) -> None:
        self._db.execute(
            "INSERT INTO ingestion_events(run_id, attempt, event_type, occurred_at, details_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (run_id, attempt, event_type, _stamp(now),
             json.dumps(details or {}, sort_keys=True, separators=(",", ":"))),
        )

    @staticmethod
    def _row(row: sqlite3.Row) -> IngestionRun:
        result = json.loads(row["result_json"]) if row["result_json"] else None
        return IngestionRun(
            run_id=row["run_id"], source_id=row["source_id"],
            idempotency_key=row["idempotency_key"], status=row["status"],
            attempt_count=row["attempt_count"], max_attempts=row["max_attempts"],
            next_attempt_at=_parse(row["next_attempt_at"]),  # type: ignore[arg-type]
            lease_owner=row["lease_owner"],
            lease_expires_at=_parse(row["lease_expires_at"]),
            last_error=row["last_error"], result=result,
        )

    def enqueue(
        self, source_id: str, idempotency_key: str, *,
        now: datetime | None = None, max_attempts: int = 3,
    ) -> IngestionRun:
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("source_id must be non-empty")
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise ValueError("idempotency_key must be non-empty")
        if isinstance(max_attempts, bool) or max_attempts < 1:
            raise ValueError("max_attempts must be a positive integer")
        if not isinstance(max_attempts, int):
            raise ValueError("max_attempts must be a positive integer")
        moment = _utc(now or datetime.now(timezone.utc), "now")
        run_id = secrets.token_hex(16)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.execute(
                    """INSERT OR IGNORE INTO ingestion_runs
                    (run_id, source_id, idempotency_key, status, attempt_count,
                     max_attempts, next_attempt_at, created_at, updated_at)
                    VALUES (?, ?, ?, 'queued', 0, ?, ?, ?, ?)""",
                    (run_id, source_id.strip(), idempotency_key.strip(),
                     max_attempts, _stamp(moment), _stamp(moment), _stamp(moment)),
                )
                row = self._db.execute(
                    "SELECT * FROM ingestion_runs WHERE idempotency_key = ?",
                    (idempotency_key.strip(),),
                ).fetchone()
                if row["source_id"] != source_id.strip():
                    raise ValueError("idempotency_key is already assigned to another source")
                if row["run_id"] == run_id:
                    self._event(run_id, 0, "enqueued", moment)
                self._db.commit()
                return self._row(row)
            except Exception:
                self._db.rollback()
                raise

    def claim_next(
        self, worker_id: str, *, now: datetime | None = None,
        lease_seconds: int = 120,
    ) -> IngestionClaim | None:
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds < 1:
            raise ValueError("lease_seconds must be a positive integer")
        moment = _utc(now or datetime.now(timezone.utc), "now")
        expires = moment + timedelta(seconds=lease_seconds)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                expired = self._db.execute(
                    """SELECT * FROM ingestion_runs
                    WHERE status = 'running' AND lease_expires_at <= ?
                    ORDER BY lease_expires_at, created_at""", (_stamp(moment),)
                ).fetchall()
                for row in expired:
                    terminal = row["attempt_count"] >= row["max_attempts"]
                    status = "failed" if terminal else "retry_wait"
                    self._db.execute(
                        """UPDATE ingestion_runs SET status = ?, lease_owner = NULL,
                        lease_token = NULL, lease_expires_at = NULL,
                        next_attempt_at = ?, last_error = ?, updated_at = ?
                        WHERE run_id = ?""",
                        (status, _stamp(moment), "worker lease expired", _stamp(moment), row["run_id"]),
                    )
                    self._event(row["run_id"], row["attempt_count"], "lease_expired", moment,
                                {"terminal": terminal})
                row = self._db.execute(
                    """SELECT * FROM ingestion_runs
                    WHERE status IN ('queued', 'retry_wait')
                      AND next_attempt_at <= ? AND attempt_count < max_attempts
                    ORDER BY next_attempt_at, created_at, run_id LIMIT 1""",
                    (_stamp(moment),),
                ).fetchone()
                if row is None:
                    self._db.commit()
                    return None
                token = secrets.token_urlsafe(32)
                attempt = row["attempt_count"] + 1
                self._db.execute(
                    """UPDATE ingestion_runs SET status = 'running', attempt_count = ?,
                    lease_owner = ?, lease_token = ?, lease_expires_at = ?, updated_at = ?
                    WHERE run_id = ?""",
                    (attempt, worker_id.strip(), token, _stamp(expires), _stamp(moment), row["run_id"]),
                )
                self._event(row["run_id"], attempt, "claimed", moment,
                            {"worker_id": worker_id.strip(), "lease_expires_at": _stamp(expires)})
                claimed = self._db.execute(
                    "SELECT * FROM ingestion_runs WHERE run_id = ?", (row["run_id"],)
                ).fetchone()
                self._db.commit()
                return IngestionClaim(self._row(claimed), token)
            except Exception:
                self._db.rollback()
                raise

    def heartbeat(
        self, run_id: str, worker_id: str, lease_token: str, *,
        now: datetime | None = None, lease_seconds: int = 120,
    ) -> IngestionRun:
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds < 1:
            raise ValueError("lease_seconds must be a positive integer")
        moment = _utc(now or datetime.now(timezone.utc), "now")
        expires = moment + timedelta(seconds=lease_seconds)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT * FROM ingestion_runs WHERE run_id = ?", (run_id,)
                ).fetchone()
                self._require_lease(row, worker_id, lease_token, moment)
                self._db.execute(
                    "UPDATE ingestion_runs SET lease_expires_at = ?, updated_at = ? WHERE run_id = ?",
                    (_stamp(expires), _stamp(moment), run_id),
                )
                self._event(run_id, row["attempt_count"], "heartbeat", moment,
                            {"lease_expires_at": _stamp(expires)})
                updated = self._db.execute(
                    "SELECT * FROM ingestion_runs WHERE run_id = ?", (run_id,)
                ).fetchone()
                self._db.commit()
                return self._row(updated)
            except Exception:
                self._db.rollback()
                raise

    @staticmethod
    def _require_lease(
        row: sqlite3.Row | None, worker_id: str, lease_token: str, now: datetime,
    ) -> None:
        if row is None:
            raise KeyError("ingestion run not found")
        if row["status"] != "running" or row["lease_owner"] != worker_id or row["lease_token"] != lease_token:
            raise ValueError("worker does not hold the active ingestion lease")
        if _parse(row["lease_expires_at"]) <= now:
            raise ValueError("ingestion lease has expired")

    def complete(
        self, run_id: str, worker_id: str, lease_token: str, result: dict[str, Any], *,
        now: datetime | None = None,
    ) -> IngestionRun:
        moment = _utc(now or datetime.now(timezone.utc), "now")
        encoded = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute("SELECT * FROM ingestion_runs WHERE run_id = ?", (run_id,)).fetchone()
                self._require_lease(row, worker_id, lease_token, moment)
                self._db.execute(
                    """UPDATE ingestion_runs SET status = 'succeeded', lease_owner = NULL,
                    lease_token = NULL, lease_expires_at = NULL, result_json = ?,
                    last_error = NULL, updated_at = ? WHERE run_id = ?""",
                    (encoded, _stamp(moment), run_id),
                )
                self._event(run_id, row["attempt_count"], "succeeded", moment)
                updated = self._db.execute("SELECT * FROM ingestion_runs WHERE run_id = ?", (run_id,)).fetchone()
                self._db.commit()
                return self._row(updated)
            except Exception:
                self._db.rollback()
                raise

    def fail(
        self, run_id: str, worker_id: str, lease_token: str, error: str, *,
        now: datetime | None = None, base_delay_seconds: int = 30,
        max_delay_seconds: int = 3600,
    ) -> IngestionRun:
        if not isinstance(error, str) or not error.strip():
            raise ValueError("error must be non-empty")
        if isinstance(base_delay_seconds, bool) or not isinstance(base_delay_seconds, int) or base_delay_seconds < 0:
            raise ValueError("base_delay_seconds must be a non-negative integer")
        if isinstance(max_delay_seconds, bool) or not isinstance(max_delay_seconds, int) or max_delay_seconds < 0:
            raise ValueError("max_delay_seconds must be a non-negative integer")
        moment = _utc(now or datetime.now(timezone.utc), "now")
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute("SELECT * FROM ingestion_runs WHERE run_id = ?", (run_id,)).fetchone()
                self._require_lease(row, worker_id, lease_token, moment)
                terminal = row["attempt_count"] >= row["max_attempts"]
                delay = min(base_delay_seconds * (2 ** max(0, row["attempt_count"] - 1)), max_delay_seconds)
                next_at = moment if terminal else moment + timedelta(seconds=delay)
                status = "failed" if terminal else "retry_wait"
                self._db.execute(
                    """UPDATE ingestion_runs SET status = ?, lease_owner = NULL,
                    lease_token = NULL, lease_expires_at = NULL, next_attempt_at = ?,
                    last_error = ?, updated_at = ? WHERE run_id = ?""",
                    (status, _stamp(next_at), error.strip()[:2000], _stamp(moment), run_id),
                )
                self._event(run_id, row["attempt_count"], status, moment,
                            {"error": error.strip()[:2000], "retry_delay_seconds": 0 if terminal else delay})
                updated = self._db.execute("SELECT * FROM ingestion_runs WHERE run_id = ?", (run_id,)).fetchone()
                self._db.commit()
                return self._row(updated)
            except Exception:
                self._db.rollback()
                raise

    def get_run(self, run_id: str) -> IngestionRun:
        with self._lock:
            row = self._db.execute("SELECT * FROM ingestion_runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise KeyError("ingestion run not found")
            return self._row(row)

    def list_events(self, run_id: str) -> tuple[dict[str, Any], ...]:
        with self._lock:
            exists = self._db.execute("SELECT 1 FROM ingestion_runs WHERE run_id = ?", (run_id,)).fetchone()
            if exists is None:
                raise KeyError("ingestion run not found")
            rows = self._db.execute(
                "SELECT attempt, event_type, occurred_at, details_json FROM ingestion_events "
                "WHERE run_id = ? ORDER BY event_id", (run_id,)
            ).fetchall()
            return tuple({
                "attempt": row["attempt"], "event_type": row["event_type"],
                "occurred_at": row["occurred_at"], "details": json.loads(row["details_json"]),
            } for row in rows)
