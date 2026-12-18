"""Durable lease-based consumer for accepted training handoffs.

Acceptance and execution are separate boundaries. Claims are at-least-once;
workers must make external training effects idempotent using the stable job ID.
"""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import re
from pathlib import Path
import secrets
import sqlite3
from typing import Any


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(timezone.utc)


def _stamp(value: datetime) -> str:
    return _utc(value).isoformat(timespec="microseconds").replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class TrainingJobClaim:
    idempotency_key: str
    contract_id: str
    payload: dict[str, Any]
    worker_id: str
    lease_token: str
    lease_expires_at: datetime
    attempt: int


class TrainingLeaseLost(RuntimeError):
    """A worker attempted to mutate a job without its current lease."""


class SQLiteTrainingWorker:
    """Single-host SQLite worker queue with expiring leases and durable receipts."""

    def __init__(self, database_path: str | Path) -> None:
        self.path = str(database_path)
        if self.path == ":memory:":
            raise ValueError("durable file-backed SQLite storage is required")
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS training_jobs (
                    idempotency_key TEXT PRIMARY KEY,
                    contract_id TEXT NOT NULL UNIQUE,
                    payload_sha256 TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending'
                        CHECK(status IN ('pending','processing','completed','dead_letter')),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    lease_owner TEXT,
                    lease_token TEXT,
                    lease_expires_at TEXT,
                    attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts >= 0),
                    completed_at TEXT,
                    failure_code TEXT
                );
                CREATE TABLE IF NOT EXISTS training_job_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    idempotency_key TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    worker_id TEXT,
                    attempt INTEGER NOT NULL,
                    occurred_at TEXT NOT NULL,
                    failure_code TEXT
                );
                CREATE INDEX IF NOT EXISTS training_job_events_job_idx
                    ON training_job_events(idempotency_key, event_id);
                CREATE TRIGGER IF NOT EXISTS training_job_events_no_update
                    BEFORE UPDATE ON training_job_events
                    BEGIN SELECT RAISE(ABORT, 'training job events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS training_job_events_no_delete
                    BEFORE DELETE ON training_job_events
                    BEGIN SELECT RAISE(ABORT, 'training job events are append-only'); END;
            """)
            # Serialize schema inspection and migration. Without this lock, two
            # first-time workers can both observe a missing column and race the
            # same ALTER TABLE, causing a duplicate-column failure.
            db.execute("BEGIN IMMEDIATE")
            try:
                # Upgrade databases created by SQLiteTrainingInbox.
                columns = {
                    row["name"] for row in db.execute("PRAGMA table_info(training_jobs)")
                }
                additions = {
                    "lease_owner": "TEXT", "lease_token": "TEXT",
                    "lease_expires_at": "TEXT",
                    "attempts": "INTEGER NOT NULL DEFAULT 0",
                    "completed_at": "TEXT", "failure_code": "TEXT",
                }
                for name, definition in additions.items():
                    if name not in columns:
                        db.execute(
                            f"ALTER TABLE training_jobs ADD COLUMN {name} {definition}"
                        )
                db.execute(
                    """CREATE INDEX IF NOT EXISTS training_jobs_claim_idx
                       ON training_jobs(status, lease_expires_at, created_at)"""
                )
                db.commit()
            except Exception:
                db.rollback()
                raise

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @staticmethod
    def _event(db: sqlite3.Connection, key: str, event_type: str,
               worker_id: str | None, attempt: int, now: str,
               failure_code: str | None = None) -> None:
        db.execute(
            """INSERT INTO training_job_events
               (idempotency_key,event_type,worker_id,attempt,occurred_at,failure_code)
               VALUES(?,?,?,?,?,?)""",
            (key, event_type, worker_id, attempt, now, failure_code),
        )

    def claim_next(
        self, worker_id: str, *, now: datetime,
        lease_seconds: int = 120, max_attempts: int = 5,
    ) -> TrainingJobClaim | None:
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds <= 0:
            raise ValueError("lease_seconds must be a positive integer")
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts <= 0:
            raise ValueError("max_attempts must be a positive integer")
        current = _utc(now)
        current_text = _stamp(current)
        expiry = _stamp(current + timedelta(seconds=lease_seconds))
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            # Exhausted jobs whose workers disappeared are moved to dead letter.
            exhausted = db.execute(
                """SELECT idempotency_key,attempts FROM training_jobs
                   WHERE status='processing' AND lease_expires_at<=? AND attempts>=?""",
                (current_text, max_attempts),
            ).fetchall()
            for row in exhausted:
                db.execute(
                    """UPDATE training_jobs SET status='dead_letter',lease_owner=NULL,
                       lease_token=NULL,lease_expires_at=NULL,failure_code='LEASE_EXHAUSTED',
                       updated_at=? WHERE idempotency_key=?""",
                    (current_text, row["idempotency_key"]),
                )
                self._event(db, row["idempotency_key"], "dead_lettered", None,
                            row["attempts"], current_text, "LEASE_EXHAUSTED")
            row = db.execute(
                """SELECT * FROM training_jobs
                   WHERE status='pending'
                      OR (status='processing' AND lease_expires_at<=? AND attempts<?)
                   ORDER BY created_at,idempotency_key LIMIT 1""",
                (current_text, max_attempts),
            ).fetchone()
            if row is None:
                db.commit()
                return None
            token = secrets.token_urlsafe(32)
            attempt = int(row["attempts"]) + 1
            db.execute(
                """UPDATE training_jobs SET status='processing',lease_owner=?,
                   lease_token=?,lease_expires_at=?,attempts=?,updated_at=?,failure_code=NULL
                   WHERE idempotency_key=?""",
                (worker_id, token, expiry, attempt, current_text, row["idempotency_key"]),
            )
            self._event(db, row["idempotency_key"], "claimed", worker_id,
                        attempt, current_text)
            db.commit()
            return TrainingJobClaim(
                idempotency_key=row["idempotency_key"], contract_id=row["contract_id"],
                payload=json.loads(row["payload_json"]), worker_id=worker_id,
                lease_token=token, lease_expires_at=current + timedelta(seconds=lease_seconds),
                attempt=attempt,
            )

    def renew(
        self, claim: TrainingJobClaim, *, now: datetime, lease_seconds: int = 120,
    ) -> datetime:
        """Extend the current unexpired lease; stale workers cannot renew."""
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds <= 0:
            raise ValueError("lease_seconds must be a positive integer")
        current = _utc(now)
        current_text = _stamp(current)
        expires = current + timedelta(seconds=lease_seconds)
        expires_text = _stamp(expires)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute(
                """UPDATE training_jobs SET lease_expires_at=?,updated_at=?
                   WHERE idempotency_key=? AND status='processing'
                     AND lease_owner=? AND lease_token=? AND lease_expires_at>?""",
                (expires_text, current_text, claim.idempotency_key,
                 claim.worker_id, claim.lease_token, current_text),
            )
            if cursor.rowcount != 1:
                db.rollback()
                raise TrainingLeaseLost("training lease is no longer current")
            self._event(db, claim.idempotency_key, "lease_renewed",
                        claim.worker_id, claim.attempt, current_text)
            db.commit()
        return expires

    def complete(self, claim: TrainingJobClaim, *, now: datetime) -> bool:
        current_text = _stamp(now)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM training_jobs WHERE idempotency_key=?",
                (claim.idempotency_key,),
            ).fetchone()
            if row is None:
                db.rollback()
                raise TrainingLeaseLost("training lease is no longer current")
            # A completion receipt is idempotent only for the exact lease that
            # committed it. Older/reclaimed workers remain fenced out.
            if row["status"] == "completed":
                if row["lease_token"] == claim.lease_token:
                    db.commit()
                    return False
                db.rollback()
                raise TrainingLeaseLost("training lease is no longer current")
            if row["lease_token"] != claim.lease_token:
                db.rollback()
                raise TrainingLeaseLost("training lease is no longer current")
            if row["status"] != "processing" or row["lease_owner"] != claim.worker_id:
                db.rollback()
                raise TrainingLeaseLost("training lease is no longer current")
            if row["lease_expires_at"] <= current_text:
                db.rollback()
                raise TrainingLeaseLost("training lease expired before completion")
            db.execute(
                """UPDATE training_jobs SET status='completed',completed_at=?,
                   updated_at=?,lease_owner=NULL,lease_expires_at=NULL
                   WHERE idempotency_key=?""",
                (current_text, current_text, claim.idempotency_key),
            )
            self._event(db, claim.idempotency_key, "completed", claim.worker_id,
                        row["attempts"], current_text)
            db.commit()
            return True

    def fail(
        self, claim: TrainingJobClaim, *, now: datetime,
        failure_code: str, retryable: bool, max_attempts: int = 5,
    ) -> str:
        if not isinstance(failure_code, str) or not failure_code.strip():
            raise ValueError("failure_code must be a non-empty sanitized code")
        if not re.fullmatch(r"[A-Z0-9_]{1,64}", failure_code):
            raise ValueError("failure_code must be a 1-64 character uppercase code")
        if not isinstance(retryable, bool):
            raise ValueError("retryable must be boolean")
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts <= 0:
            raise ValueError("max_attempts must be a positive integer")
        current_text = _stamp(now)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM training_jobs WHERE idempotency_key=?",
                (claim.idempotency_key,),
            ).fetchone()
            if row is None or row["status"] != "processing" or row["lease_token"] != claim.lease_token or row["lease_owner"] != claim.worker_id:
                db.rollback()
                raise TrainingLeaseLost("training lease is no longer current")
            if row["lease_expires_at"] <= current_text:
                db.rollback()
                raise TrainingLeaseLost("training lease expired before failure acknowledgement")
            dead = (not retryable) or int(row["attempts"]) >= max_attempts
            status = "dead_letter" if dead else "pending"
            event = "dead_lettered" if dead else "retry_scheduled"
            db.execute(
                """UPDATE training_jobs SET status=?,failure_code=?,updated_at=?,
                   lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL
                   WHERE idempotency_key=?""",
                (status, failure_code, current_text, claim.idempotency_key),
            )
            self._event(db, claim.idempotency_key, event, claim.worker_id,
                        row["attempts"], current_text, failure_code)
            db.commit()
            return status

    def get_job(self, idempotency_key: str) -> dict[str, Any] | None:
        with closing(self._connect()) as db:
            row = db.execute("SELECT * FROM training_jobs WHERE idempotency_key=?",
                             (idempotency_key,)).fetchone()
        return dict(row) if row else None

    def list_events(self, idempotency_key: str) -> tuple[dict[str, Any], ...]:
        with closing(self._connect()) as db:
            rows = db.execute(
                """SELECT event_id,idempotency_key,event_type,worker_id,attempt,
                   occurred_at,failure_code FROM training_job_events
                   WHERE idempotency_key=? ORDER BY event_id""",
                (idempotency_key,),
            ).fetchall()
        return tuple(dict(row) for row in rows)
