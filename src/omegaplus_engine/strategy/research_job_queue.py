"""Durable, bounded job queue for explicitly scheduled research cycles.

The queue stores work requests and leases only. It does not create a scheduler,
fetch data, execute cycles, or authorize model promotion.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import hashlib
import sqlite3
from pathlib import Path
from typing import Any, Mapping


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _encode(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("job payload must be finite JSON data") from exc


def _execute_script_transactionally(db: sqlite3.Connection, script: str) -> None:
    """Execute SQL statements without executescript's implicit transaction commit."""
    statement = ""
    for line in script.splitlines():
        statement += line + "\n"
        if sqlite3.complete_statement(statement):
            sql = statement.strip()
            if sql:
                db.execute(sql)
            statement = ""
    if statement.strip():
        raise ValueError("incomplete SQLite schema statement")


class ResearchJobQueue:
    """SQLite queue with idempotent enqueue, atomic claims, retries, and audit events."""

    def __init__(self, database: str | Path):
        self.database = str(database)
        if self.database == ":memory:":
            raise ValueError("job queue requires a file-backed SQLite database")
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                _execute_script_transactionally(db, """
                    DROP TRIGGER IF EXISTS research_job_checkpoints_no_update;
                    DROP TRIGGER IF EXISTS research_job_checkpoints_no_delete;
                    CREATE TABLE IF NOT EXISTS research_jobs (
                        job_id TEXT PRIMARY KEY,
                        idempotency_key TEXT NOT NULL UNIQUE,
                        payload_json TEXT NOT NULL,
                        status TEXT NOT NULL CHECK(status IN ('queued','running','completed','failed')),
                        scheduled_at_utc TEXT NOT NULL,
                        next_attempt_at_utc TEXT NOT NULL,
                        attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts >= 0),
                        max_attempts INTEGER NOT NULL CHECK(max_attempts BETWEEN 1 AND 10),
                        lease_owner TEXT,
                        lease_expires_utc TEXT,
                        last_error TEXT,
                        created_at_utc TEXT NOT NULL,
                        updated_at_utc TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_research_jobs_due
                        ON research_jobs(status, next_attempt_at_utc, scheduled_at_utc);
                    CREATE TABLE IF NOT EXISTS research_job_events (
                        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        job_id TEXT NOT NULL REFERENCES research_jobs(job_id),
                        event_type TEXT NOT NULL,
                        worker_id TEXT,
                        details_json TEXT NOT NULL,
                        occurred_at_utc TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS research_job_checkpoints (
                        checkpoint_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        job_id TEXT NOT NULL REFERENCES research_jobs(job_id),
                        checkpoint_key TEXT NOT NULL,
                        sequence INTEGER NOT NULL CHECK(sequence >= 1),
                        payload_json TEXT NOT NULL,
                        fingerprint TEXT NOT NULL,
                        created_at_utc TEXT NOT NULL,
                        UNIQUE(job_id, checkpoint_key),
                        UNIQUE(job_id, sequence)
                    );
                """)
                # Migrate legacy hashes while holding the writer lock.
                rows = db.execute(
                    "SELECT * FROM research_job_checkpoints ORDER BY job_id, sequence"
                ).fetchall()
                for row in rows:
                    payload_hash = "sha256:" + hashlib.sha256(
                        row["payload_json"].encode("utf-8")
                    ).hexdigest()
                    if row["fingerprint"] == payload_hash:
                        envelope = {
                            "job_id": row["job_id"], "checkpoint_key": row["checkpoint_key"],
                            "sequence": row["sequence"], "payload_json": row["payload_json"],
                            "created_at_utc": row["created_at_utc"],
                        }
                        fingerprint = "sha256:" + hashlib.sha256(
                            _encode(envelope).encode("utf-8")
                        ).hexdigest()
                        db.execute(
                            "UPDATE research_job_checkpoints SET fingerprint=? WHERE checkpoint_id=?",
                            (fingerprint, row["checkpoint_id"]),
                        )
                _execute_script_transactionally(db, """
                    CREATE TRIGGER research_job_checkpoints_no_update
                    BEFORE UPDATE ON research_job_checkpoints
                    BEGIN
                        SELECT RAISE(ABORT, 'research job checkpoints are immutable');
                    END;
                    CREATE TRIGGER research_job_checkpoints_no_delete
                    BEFORE DELETE ON research_job_checkpoints
                    BEGIN
                        SELECT RAISE(ABORT, 'research job checkpoints are immutable');
                    END;
                    CREATE TRIGGER IF NOT EXISTS research_job_events_no_update
                    BEFORE UPDATE ON research_job_events
                    BEGIN
                        SELECT RAISE(ABORT, 'research job audit events are immutable');
                    END;
                    CREATE TRIGGER IF NOT EXISTS research_job_events_no_delete
                    BEFORE DELETE ON research_job_events
                    BEGIN
                        SELECT RAISE(ABORT, 'research job audit events are immutable');
                    END;
                """)
                db.commit()
            except Exception:
                db.rollback()
                raise

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=10000")
        return db

    @staticmethod
    def _event(db: sqlite3.Connection, job_id: str, event: str,
               worker_id: str | None, details: Mapping[str, Any], now: str) -> None:
        db.execute(
            "INSERT INTO research_job_events(job_id,event_type,worker_id,details_json,occurred_at_utc) VALUES(?,?,?,?,?)",
            (job_id, event, worker_id, _encode(dict(details)), now),
        )

    def enqueue(self, job_id: str, idempotency_key: str, payload: Mapping[str, Any], *,
                scheduled_at_utc: datetime, now_utc: datetime,
                max_attempts: int = 3) -> dict:
        now = _utc(now_utc, "now_utc")
        scheduled = _utc(scheduled_at_utc, "scheduled_at_utc")
        if not isinstance(job_id, str) or not job_id.strip():
            raise ValueError("job_id must be non-empty")
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise ValueError("idempotency_key must be non-empty")
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or not 1 <= max_attempts <= 10:
            raise ValueError("max_attempts must be an integer from 1 to 10")
        encoded = _encode(dict(payload))
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT * FROM research_jobs WHERE idempotency_key=?", (idempotency_key,)
            ).fetchone()
            if existing:
                if existing["payload_json"] != encoded or existing["job_id"] != job_id:
                    raise ValueError("idempotency key already belongs to a different job payload")
                db.commit()
                return self.get_job(job_id)
            db.execute(
                """INSERT INTO research_jobs(
                    job_id,idempotency_key,payload_json,status,scheduled_at_utc,
                    next_attempt_at_utc,max_attempts,created_at_utc,updated_at_utc
                ) VALUES(?,?,?,'queued',?,?,?,?,?)""",
                (job_id, idempotency_key, encoded, scheduled.isoformat(),
                 scheduled.isoformat(), max_attempts, now.isoformat(), now.isoformat()),
            )
            self._event(db, job_id, "enqueued", None,
                        {"scheduled_at_utc": scheduled.isoformat(), "max_attempts": max_attempts},
                        now.isoformat())
            db.commit()
        return self.get_job(job_id)

    def claim_next(self, worker_id: str, *, now_utc: datetime, lease_seconds: int = 300) -> dict | None:
        now = _utc(now_utc, "now_utc")
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 1 <= lease_seconds <= 3600:
            raise ValueError("lease_seconds must be an integer from 1 to 3600")
        now_s = now.isoformat()
        expiry = (now + timedelta(seconds=lease_seconds)).isoformat()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            expired = db.execute(
                """SELECT * FROM research_jobs WHERE status='running'
                   AND lease_expires_utc IS NOT NULL AND lease_expires_utc<=?""", (now_s,)
            ).fetchall()
            for row in expired:
                status = "failed" if row["attempts"] >= row["max_attempts"] else "queued"
                next_at = now_s
                db.execute(
                    """UPDATE research_jobs SET status=?,lease_owner=NULL,lease_expires_utc=NULL,
                       next_attempt_at_utc=?,updated_at_utc=? WHERE job_id=?""",
                    (status, next_at, now_s, row["job_id"]),
                )
                self._event(db, row["job_id"], "lease_expired",
                            row["lease_owner"], {"requeued": status == "queued"}, now_s)
            row = db.execute(
                """SELECT * FROM research_jobs WHERE status='queued'
                   AND scheduled_at_utc<=? AND next_attempt_at_utc<=?
                   ORDER BY scheduled_at_utc,created_at_utc,job_id LIMIT 1""",
                (now_s, now_s),
            ).fetchone()
            if row is None:
                db.commit()
                return None
            attempt = row["attempts"] + 1
            db.execute(
                """UPDATE research_jobs SET status='running',attempts=?,lease_owner=?,
                   lease_expires_utc=?,updated_at_utc=? WHERE job_id=?""",
                (attempt, worker_id, expiry, now_s, row["job_id"]),
            )
            self._event(db, row["job_id"], "claimed", worker_id,
                        {"attempt": attempt, "lease_expires_utc": expiry}, now_s)
            db.commit()
        return self.get_job(row["job_id"])

    def complete(self, job_id: str, worker_id: str, *, now_utc: datetime,
                 result: Mapping[str, Any] | None = None) -> dict:
        now = _utc(now_utc, "now_utc")
        details = dict(result or {})
        encoded = _encode(details)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM research_jobs WHERE job_id=?", (job_id,)).fetchone()
            if row is None:
                raise KeyError(job_id)
            self._assert_live_owner(row, worker_id, now)
            db.execute(
                """UPDATE research_jobs SET status='completed',lease_owner=NULL,
                   lease_expires_utc=NULL,updated_at_utc=? WHERE job_id=?""",
                (now.isoformat(), job_id),
            )
            self._event(db, job_id, "completed", worker_id, {"result": json.loads(encoded)}, now.isoformat())
            db.commit()
        return self.get_job(job_id)

    def renew_lease(self, job_id: str, worker_id: str, *, now_utc: datetime,
                    lease_seconds: int = 300) -> dict:
        """Extend a live lease for its current owner and append an audit event."""
        now = _utc(now_utc, "now_utc")
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 1 <= lease_seconds <= 3600:
            raise ValueError("lease_seconds must be an integer from 1 to 3600")
        expiry = (now + timedelta(seconds=lease_seconds)).isoformat()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM research_jobs WHERE job_id=?", (job_id,)).fetchone()
            if row is None:
                raise KeyError(job_id)
            self._assert_live_owner(row, worker_id, now)
            previous_expiry = row["lease_expires_utc"]
            db.execute(
                """UPDATE research_jobs SET lease_expires_utc=?,updated_at_utc=?
                   WHERE job_id=?""",
                (expiry, now.isoformat(), job_id),
            )
            self._event(
                db, job_id, "lease_renewed", worker_id,
                {"previous_lease_expires_utc": previous_expiry,
                 "lease_expires_utc": expiry}, now.isoformat(),
            )
            db.commit()
        return self.get_job(job_id)

    def fail(self, job_id: str, worker_id: str, error: str, *, now_utc: datetime,
             retry_delay_seconds: int = 60) -> dict:
        now = _utc(now_utc, "now_utc")
        if not isinstance(error, str) or not error.strip():
            raise ValueError("error must be non-empty")
        if isinstance(retry_delay_seconds, bool) or not isinstance(retry_delay_seconds, int) or not 0 <= retry_delay_seconds <= 86400:
            raise ValueError("retry_delay_seconds must be an integer from 0 to 86400")
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM research_jobs WHERE job_id=?", (job_id,)).fetchone()
            if row is None:
                raise KeyError(job_id)
            self._assert_live_owner(row, worker_id, now)
            retry = row["attempts"] < row["max_attempts"]
            status = "queued" if retry else "failed"
            next_at = (now + timedelta(seconds=retry_delay_seconds)).isoformat()
            db.execute(
                """UPDATE research_jobs SET status=?,next_attempt_at_utc=?,last_error=?,
                   lease_owner=NULL,lease_expires_utc=NULL,updated_at_utc=? WHERE job_id=?""",
                (status, next_at, error[:2000], now.isoformat(), job_id),
            )
            self._event(db, job_id, "retry_scheduled" if retry else "failed", worker_id,
                        {"error": error[:2000], "next_attempt_at_utc": next_at}, now.isoformat())
            db.commit()
        return self.get_job(job_id)

    @staticmethod
    def _assert_live_owner(row: sqlite3.Row, worker_id: str, now: datetime) -> None:
        expiry = row["lease_expires_utc"]
        if row["status"] != "running" or row["lease_owner"] != worker_id or not expiry:
            raise RuntimeError("active job lease owner required")
        if datetime.fromisoformat(expiry) <= now:
            raise RuntimeError("job lease has expired")

    def get_job(self, job_id: str) -> dict:
        with closing(self._connect()) as db:
            row = db.execute("SELECT * FROM research_jobs WHERE job_id=?", (job_id,)).fetchone()
        if row is None:
            raise KeyError(job_id)
        result = dict(row)
        result["payload"] = json.loads(result.pop("payload_json"))
        return result

    def save_checkpoint(self, job_id: str, worker_id: str, checkpoint_key: str,
                        payload: Mapping[str, Any], *, now_utc: datetime) -> dict:
        """Persist an immutable, idempotent progress checkpoint under a live lease."""
        now = _utc(now_utc, "now_utc")
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        if not isinstance(checkpoint_key, str) or not checkpoint_key.strip():
            raise ValueError("checkpoint_key must be non-empty")
        if not isinstance(payload, Mapping):
            raise ValueError("checkpoint payload must be a mapping")
        encoded = _encode(dict(payload))
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            job = db.execute("SELECT * FROM research_jobs WHERE job_id=?", (job_id,)).fetchone()
            if job is None:
                raise KeyError(job_id)
            self._assert_live_owner(job, worker_id, now)
            existing = db.execute(
                "SELECT * FROM research_job_checkpoints WHERE job_id=? AND checkpoint_key=?",
                (job_id, checkpoint_key),
            ).fetchone()
            if existing is not None:
                if existing["payload_json"] != encoded:
                    raise ValueError("checkpoint key already belongs to different checkpoint data")
                db.commit()
                return self._checkpoint_dict(existing)
            sequence = db.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 AS next_sequence "
                "FROM research_job_checkpoints WHERE job_id=?", (job_id,)
            ).fetchone()["next_sequence"]
            envelope = {
                "job_id": job_id, "checkpoint_key": checkpoint_key,
                "sequence": sequence, "payload_json": encoded,
                "created_at_utc": now.isoformat(),
            }
            fingerprint = "sha256:" + hashlib.sha256(_encode(envelope).encode("utf-8")).hexdigest()
            cursor = db.execute(
                """INSERT INTO research_job_checkpoints(
                    job_id,checkpoint_key,sequence,payload_json,fingerprint,created_at_utc
                ) VALUES(?,?,?,?,?,?)""",
                (job_id, checkpoint_key, sequence, encoded, fingerprint, now.isoformat()),
            )
            checkpoint = db.execute(
                "SELECT * FROM research_job_checkpoints WHERE checkpoint_id=?",
                (cursor.lastrowid,),
            ).fetchone()
            self._event(
                db, job_id, "checkpoint_saved", worker_id,
                {"checkpoint_key": checkpoint_key, "sequence": sequence,
                 "fingerprint": fingerprint}, now.isoformat(),
            )
            db.commit()
        return self._checkpoint_dict(checkpoint)

    @staticmethod
    def _checkpoint_dict(row: sqlite3.Row) -> dict:
        result = dict(row)
        payload_json = result.pop("payload_json")
        try:
            payload = json.loads(payload_json)
        except (TypeError, ValueError) as exc:
            raise ValueError("research job checkpoint payload is corrupt") from exc
        envelope = {
            "job_id": result["job_id"], "checkpoint_key": result["checkpoint_key"],
            "sequence": result["sequence"], "payload_json": payload_json,
            "created_at_utc": result["created_at_utc"],
        }
        expected = "sha256:" + hashlib.sha256(_encode(envelope).encode("utf-8")).hexdigest()
        if result.get("fingerprint") != expected:
            raise ValueError("research job checkpoint fingerprint verification failed")
        result["payload"] = payload
        return result

    def get_latest_checkpoint(self, job_id: str) -> dict | None:
        """Return the latest checkpoint only after validating the complete history."""
        checkpoints = self.list_checkpoints(job_id)
        return None if not checkpoints else checkpoints[-1]

    def list_checkpoints(self, job_id: str) -> list[dict]:
        """List checkpoints and reconcile them against audit events in one snapshot."""
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            try:
                job = db.execute(
                    "SELECT 1 FROM research_jobs WHERE job_id=?", (job_id,)
                ).fetchone()
                if job is None:
                    raise KeyError(job_id)
                rows = db.execute(
                    "SELECT * FROM research_job_checkpoints WHERE job_id=? ORDER BY sequence",
                    (job_id,),
                ).fetchall()
                event_rows = db.execute(
                    "SELECT event_id, details_json, occurred_at_utc FROM research_job_events "
                    "WHERE job_id=? AND event_type='checkpoint_saved' ORDER BY event_id",
                    (job_id,),
                ).fetchall()
                checkpoints = [self._checkpoint_dict(row) for row in rows]
                if [item["sequence"] for item in checkpoints] != list(
                    range(1, len(checkpoints) + 1)
                ):
                    raise ValueError("research job checkpoint sequence is incomplete")
                if len(event_rows) != len(checkpoints):
                    raise ValueError(
                        "research job checkpoint history does not match its audit events"
                    )
                for checkpoint, event in zip(checkpoints, event_rows):
                    try:
                        details = json.loads(event["details_json"])
                    except (TypeError, ValueError) as exc:
                        raise ValueError("research job checkpoint audit details are corrupt") from exc
                    expected_details = {
                        "checkpoint_key": checkpoint["checkpoint_key"],
                        "sequence": checkpoint["sequence"],
                        "fingerprint": checkpoint["fingerprint"],
                    }
                    if details != expected_details or event["occurred_at_utc"] != checkpoint["created_at_utc"]:
                        raise ValueError(
                            "research job checkpoint metadata does not match its audit event"
                        )
                db.commit()
                return checkpoints
            except Exception:
                db.rollback()
                raise

    def list_events(self, job_id: str) -> list[dict]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT * FROM research_job_events WHERE job_id=? ORDER BY event_id", (job_id,)
            ).fetchall()
        return [{**dict(row), "details": json.loads(row["details_json"])} for row in rows]
