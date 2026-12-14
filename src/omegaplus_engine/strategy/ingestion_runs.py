"""Durable, restart-safe lifecycle registry for shadow ingestion runs.

The registry coordinates already-configured ingestion work. It does not fetch
provider data, schedule itself, or write forecast/settlement evidence. Run
identity and lifecycle events are durable; mutable state is a transactional
projection over an append-only event history.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import threading


_FINGERPRINT = re.compile(r"^sha256:[0-9a-f]{64}$")
_TERMINAL = {"completed", "blocked"}


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _stamp(value: datetime) -> str:
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _fingerprint(value: str, name: str) -> str:
    if not isinstance(value, str) or not _FINGERPRINT.fullmatch(value):
        raise ValueError(f"{name} must be a lowercase SHA-256 fingerprint")
    return value


def _nonempty(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty")
    return value.strip()


def _positive_int(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


@dataclass(frozen=True, slots=True)
class IngestionRun:
    run_id: str
    idempotency_key: str
    input_fingerprint: str
    policy_version: str
    window_start_utc: str
    window_end_utc: str
    status: str
    attempts: int
    lease_owner: str | None
    lease_until_utc: str | None
    output_fingerprint: str | None
    blocked_reason: str | None
    last_error: str | None
    created_at_utc: str
    updated_at_utc: str


class DurableIngestionRunRegistry:
    """SQLite-backed run coordinator with leases, retries and immutable events.

    Reopening the same database resumes the persisted lifecycle. A worker may
    complete a run only while it owns an unexpired lease. Expired running work
    can be reclaimed; failed work can be retried. Completed and blocked runs
    are terminal. The idempotency key is bound permanently to one input,
    policy and UTC window identity.
    """

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._connection = sqlite3.connect(
            str(database), check_same_thread=False, isolation_level=None, timeout=30,
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA busy_timeout = 30000")
        self._lock = threading.RLock()
        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS ingestion_runs (
                run_id TEXT PRIMARY KEY,
                idempotency_key TEXT NOT NULL UNIQUE,
                input_fingerprint TEXT NOT NULL,
                policy_version TEXT NOT NULL,
                window_start_utc TEXT NOT NULL,
                window_end_utc TEXT NOT NULL,
                created_at_utc TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS ingestion_run_state (
                run_id TEXT PRIMARY KEY REFERENCES ingestion_runs(run_id),
                status TEXT NOT NULL CHECK(status IN ('queued','running','completed','blocked','failed')),
                attempts INTEGER NOT NULL CHECK(attempts >= 0),
                lease_owner TEXT,
                lease_until_utc TEXT,
                output_fingerprint TEXT,
                blocked_reason TEXT,
                last_error TEXT,
                updated_at_utc TEXT NOT NULL,
                CHECK((status = 'running' AND lease_owner IS NOT NULL AND lease_until_utc IS NOT NULL)
                   OR (status != 'running' AND lease_owner IS NULL AND lease_until_utc IS NULL))
            );
            CREATE TABLE IF NOT EXISTS ingestion_run_events (
                event_seq INTEGER PRIMARY KEY AUTOINCREMENT,
                event_fingerprint TEXT NOT NULL UNIQUE,
                run_id TEXT NOT NULL REFERENCES ingestion_runs(run_id),
                event_type TEXT NOT NULL CHECK(event_type IN
                    ('queued','claimed','completed','blocked','failed')),
                attempt INTEGER NOT NULL CHECK(attempt >= 0),
                worker_id TEXT,
                occurred_at_utc TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_ingestion_events_run
                ON ingestion_run_events(run_id, event_seq);
            CREATE TRIGGER IF NOT EXISTS ingestion_runs_no_update
                BEFORE UPDATE ON ingestion_runs
                BEGIN SELECT RAISE(ABORT, 'ingestion run identity is immutable'); END;
            CREATE TRIGGER IF NOT EXISTS ingestion_runs_no_delete
                BEFORE DELETE ON ingestion_runs
                BEGIN SELECT RAISE(ABORT, 'ingestion runs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ingestion_run_events_no_update
                BEFORE UPDATE ON ingestion_run_events
                BEGIN SELECT RAISE(ABORT, 'ingestion run events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ingestion_run_events_no_delete
                BEFORE DELETE ON ingestion_run_events
                BEGIN SELECT RAISE(ABORT, 'ingestion run events are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    @staticmethod
    def _event_fingerprint(run_id: str, event_type: str, attempt: int,
                           worker_id: str | None, occurred: str, payload: dict) -> str:
        encoded = json.dumps(
            {"run_id": run_id, "event_type": event_type, "attempt": attempt,
             "worker_id": worker_id, "occurred_at_utc": occurred, "payload": payload},
            sort_keys=True, separators=(",", ":"), allow_nan=False,
        )
        return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def _append_event(self, run_id: str, event_type: str, attempt: int,
                      worker_id: str | None, occurred: str, payload: dict) -> None:
        fingerprint = self._event_fingerprint(
            run_id, event_type, attempt, worker_id, occurred, payload
        )
        self._connection.execute(
            "INSERT INTO ingestion_run_events "
            "(event_fingerprint, run_id, event_type, attempt, worker_id, occurred_at_utc, payload_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (fingerprint, run_id, event_type, attempt, worker_id, occurred,
             json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)),
        )

    def create_run(
        self, idempotency_key: str, input_fingerprint: str, policy_version: str,
        *, window_start_utc: datetime, window_end_utc: datetime,
        created_at_utc: datetime | None = None,
    ) -> IngestionRun:
        key = _nonempty(idempotency_key, "idempotency_key")
        input_fp = _fingerprint(input_fingerprint, "input_fingerprint")
        policy = _nonempty(policy_version, "policy_version")
        start = _utc(window_start_utc, "window_start_utc")
        end = _utc(window_end_utc, "window_end_utc")
        if start >= end:
            raise ValueError("window_start_utc must be earlier than window_end_utc")
        created = _utc(created_at_utc or datetime.now(timezone.utc), "created_at_utc")
        run_id = "ingestion_" + hashlib.sha256(key.encode("utf-8")).hexdigest()
        identity = (input_fp, policy, _stamp(start), _stamp(end))
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                existing = self._connection.execute(
                    "SELECT run_id, input_fingerprint, policy_version, window_start_utc, window_end_utc "
                    "FROM ingestion_runs WHERE idempotency_key = ?", (key,)
                ).fetchone()
                if existing is not None:
                    actual = (existing["input_fingerprint"], existing["policy_version"],
                              existing["window_start_utc"], existing["window_end_utc"])
                    if actual != identity:
                        raise ValueError("idempotency_key is already bound to a different run identity")
                    self._connection.execute("COMMIT")
                    return self.get_run(existing["run_id"])
                self._connection.execute(
                    "INSERT INTO ingestion_runs VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (run_id, key, *identity, _stamp(created)),
                )
                self._connection.execute(
                    "INSERT INTO ingestion_run_state "
                    "(run_id,status,attempts,updated_at_utc) VALUES (?,'queued',0,?)",
                    (run_id, _stamp(created)),
                )
                self._append_event(run_id, "queued", 0, None, _stamp(created), {})
                self._connection.execute("COMMIT")
                return self.get_run(run_id)
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def claim_run(self, run_id: str, worker_id: str, *,
                  now_utc: datetime | None = None, lease_seconds: int = 300) -> IngestionRun | None:
        run = _nonempty(run_id, "run_id")
        worker = _nonempty(worker_id, "worker_id")
        now = _utc(now_utc or datetime.now(timezone.utc), "now_utc")
        lease = _positive_int(lease_seconds, "lease_seconds")
        now_text = _stamp(now)
        until_text = _stamp(now + timedelta(seconds=lease))
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                state = self._connection.execute(
                    "SELECT * FROM ingestion_run_state WHERE run_id = ?", (run,)
                ).fetchone()
                if state is None:
                    raise KeyError(f"unknown ingestion run: {run}")
                status = state["status"]
                expired = (status == "running" and state["lease_until_utc"] <= now_text)
                if status in _TERMINAL or (status == "running" and not expired):
                    self._connection.execute("COMMIT")
                    return None
                if status not in {"queued", "failed", "running"}:
                    raise ValueError(f"run cannot be claimed from status {status}")
                attempt = state["attempts"] + 1
                self._connection.execute(
                    "UPDATE ingestion_run_state SET status='running', attempts=?, lease_owner=?, "
                    "lease_until_utc=?, output_fingerprint=NULL, blocked_reason=NULL, last_error=NULL, "
                    "updated_at_utc=? WHERE run_id=?",
                    (attempt, worker, until_text, now_text, run),
                )
                self._append_event(run, "claimed", attempt, worker, now_text,
                                   {"lease_until_utc": until_text, "reclaimed_expired_lease": expired})
                self._connection.execute("COMMIT")
                return self.get_run(run)
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def _finish(self, run_id: str, worker_id: str, event_type: str, *,
                now_utc: datetime | None, payload: dict) -> IngestionRun:
        run = _nonempty(run_id, "run_id")
        worker = _nonempty(worker_id, "worker_id")
        now = _utc(now_utc or datetime.now(timezone.utc), "now_utc")
        now_text = _stamp(now)
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                state = self._connection.execute(
                    "SELECT * FROM ingestion_run_state WHERE run_id = ?", (run,)
                ).fetchone()
                if state is None:
                    raise KeyError(f"unknown ingestion run: {run}")
                if state["status"] != "running" or state["lease_owner"] != worker:
                    raise ValueError("worker does not own the active ingestion run lease")
                if state["lease_until_utc"] <= now_text:
                    raise ValueError("ingestion run lease has expired")
                self._connection.execute(
                    "UPDATE ingestion_run_state SET status=?, lease_owner=NULL, lease_until_utc=NULL, "
                    "output_fingerprint=?, blocked_reason=?, last_error=?, updated_at_utc=? WHERE run_id=?",
                    (event_type, payload.get("output_fingerprint"), payload.get("reason"),
                     payload.get("error"), now_text, run),
                )
                self._append_event(run, event_type, state["attempts"], worker, now_text, payload)
                self._connection.execute("COMMIT")
                return self.get_run(run)
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def complete_run(self, run_id: str, worker_id: str, output_fingerprint: str, *,
                     now_utc: datetime | None = None) -> IngestionRun:
        output = _fingerprint(output_fingerprint, "output_fingerprint")
        return self._finish(run_id, worker_id, "completed", now_utc=now_utc,
                            payload={"output_fingerprint": output})

    def block_run(self, run_id: str, worker_id: str, reason: str, *,
                  now_utc: datetime | None = None) -> IngestionRun:
        why = _nonempty(reason, "reason")
        return self._finish(run_id, worker_id, "blocked", now_utc=now_utc,
                            payload={"reason": why})

    def fail_run(self, run_id: str, worker_id: str, error: str, *,
                 now_utc: datetime | None = None) -> IngestionRun:
        message = _nonempty(error, "error")
        return self._finish(run_id, worker_id, "failed", now_utc=now_utc,
                            payload={"error": message})

    def get_run(self, run_id: str) -> IngestionRun:
        run = _nonempty(run_id, "run_id")
        with self._lock:
            row = self._connection.execute(
                "SELECT r.*, s.status, s.attempts, s.lease_owner, s.lease_until_utc, "
                "s.output_fingerprint, s.blocked_reason, s.last_error, s.updated_at_utc "
                "FROM ingestion_runs r JOIN ingestion_run_state s USING(run_id) WHERE run_id=?",
                (run,),
            ).fetchone()
            if row is None:
                raise KeyError(f"unknown ingestion run: {run}")
            return IngestionRun(
                run_id=row["run_id"], idempotency_key=row["idempotency_key"],
                input_fingerprint=row["input_fingerprint"], policy_version=row["policy_version"],
                window_start_utc=row["window_start_utc"], window_end_utc=row["window_end_utc"],
                status=row["status"], attempts=row["attempts"], lease_owner=row["lease_owner"],
                lease_until_utc=row["lease_until_utc"], output_fingerprint=row["output_fingerprint"],
                blocked_reason=row["blocked_reason"], last_error=row["last_error"],
                created_at_utc=row["created_at_utc"], updated_at_utc=row["updated_at_utc"],
            )

    def list_events(self, run_id: str) -> tuple[dict, ...]:
        run = _nonempty(run_id, "run_id")
        with self._lock:
            if self._connection.execute(
                "SELECT 1 FROM ingestion_runs WHERE run_id=?", (run,)
            ).fetchone() is None:
                raise KeyError(f"unknown ingestion run: {run}")
            rows = self._connection.execute(
                "SELECT event_seq,event_fingerprint,event_type,attempt,worker_id,occurred_at_utc,payload_json "
                "FROM ingestion_run_events WHERE run_id=? ORDER BY event_seq", (run,)
            ).fetchall()
            return tuple({
                "event_seq": row["event_seq"], "event_fingerprint": row["event_fingerprint"],
                "event_type": row["event_type"], "attempt": row["attempt"],
                "worker_id": row["worker_id"], "occurred_at_utc": row["occurred_at_utc"],
                "payload": json.loads(row["payload_json"]),
            } for row in rows)
