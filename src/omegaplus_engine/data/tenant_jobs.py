"""Durable account-scoped background jobs with leases and bounded retries.

The account_id passed to this module must be resolved by trusted server-side
authentication/authorization code. Never copy it directly from an untrusted
request body or accept bearer tokens in job payloads.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import threading
import uuid
from typing import Callable, Mapping


_TERMINAL = {"succeeded", "failed", "cancelled"}
_STATES = {"queued", "running", *_TERMINAL}


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(timezone.utc)


def _stamp(value: datetime) -> str:
    return _utc(value).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _payload(value: Mapping[str, object]) -> tuple[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError("payload must be a JSON object")
    try:
        encoded = json.dumps(dict(value), sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("payload must contain finite JSON-compatible values") from exc
    if len(encoded.encode("utf-8")) > 65536:
        raise ValueError("payload exceeds 65536 bytes")
    return encoded, "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class TenantJob:
    job_id: str
    account_id: str
    idempotency_key: str
    job_type: str
    state: str
    attempts: int
    max_attempts: int
    created_at_utc: str
    updated_at_utc: str
    next_attempt_at_utc: str
    lease_expires_at_utc: str | None
    lease_token: str | None
    failure_code: str | None
    payload_fingerprint: str
    payload: dict


class TenantJobQueue:
    """A durable SQLite queue whose database and every operation are account scoped."""

    def __init__(self, database_path: str | Path, account_id: str) -> None:
        if not isinstance(account_id, str) or not account_id.strip() or len(account_id) > 256:
            raise ValueError("account_id must be a non-empty bounded identifier")
        if any(ord(char) < 32 for char in account_id):
            raise ValueError("account_id contains control characters")
        self.account_id = account_id.strip()
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.database_path), timeout=30, isolation_level=None,
                                   check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS tenant_jobs (
                job_id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                job_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                payload_fingerprint TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('queued','running','succeeded','failed','cancelled')),
                attempts INTEGER NOT NULL,
                max_attempts INTEGER NOT NULL,
                created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL,
                next_attempt_at_utc TEXT NOT NULL,
                lease_expires_at_utc TEXT,
                lease_token TEXT,
                failure_code TEXT,
                UNIQUE(account_id, idempotency_key)
            );
            CREATE INDEX IF NOT EXISTS tenant_jobs_due
                ON tenant_jobs(state, next_attempt_at_utc, created_at_utc);
            CREATE TRIGGER IF NOT EXISTS tenant_jobs_account_immutable
                BEFORE UPDATE OF account_id, job_id, idempotency_key, job_type,
                                 payload_json, payload_fingerprint ON tenant_jobs
                BEGIN SELECT RAISE(ABORT, 'job identity and payload are immutable'); END;
        """)
        try:
            os.chmod(self.database_path, 0o600)
        except OSError:
            pass

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _row(self, row: sqlite3.Row | None) -> TenantJob | None:
        if row is None:
            return None
        if row["account_id"] != self.account_id:
            raise PermissionError("job belongs to another account")
        return TenantJob(
            job_id=row["job_id"], account_id=row["account_id"],
            idempotency_key=row["idempotency_key"], job_type=row["job_type"],
            state=row["state"], attempts=row["attempts"], max_attempts=row["max_attempts"],
            created_at_utc=row["created_at_utc"], updated_at_utc=row["updated_at_utc"],
            next_attempt_at_utc=row["next_attempt_at_utc"],
            lease_expires_at_utc=row["lease_expires_at_utc"],
            lease_token=row["lease_token"],
            failure_code=row["failure_code"], payload_fingerprint=row["payload_fingerprint"],
            payload=json.loads(row["payload_json"]),
        )

    def enqueue(self, idempotency_key: str, job_type: str, payload: Mapping[str, object], *,
                max_attempts: int = 3, now: datetime | None = None) -> TenantJob:
        for name, value in (("idempotency_key", idempotency_key), ("job_type", job_type)):
            if not isinstance(value, str) or not value.strip() or len(value) > 200:
                raise ValueError(f"{name} must be a non-empty bounded string")
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or not 1 <= max_attempts <= 20:
            raise ValueError("max_attempts must be between 1 and 20")
        encoded, fingerprint = _payload(payload)
        moment = _stamp(now or datetime.now(timezone.utc))
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.execute(
                    """INSERT OR IGNORE INTO tenant_jobs
                    (job_id,account_id,idempotency_key,job_type,payload_json,payload_fingerprint,
                     state,attempts,max_attempts,created_at_utc,updated_at_utc,next_attempt_at_utc)
                    VALUES (?,?,?,?,?,?,'queued',0,?,?,?,?)""",
                    (str(uuid.uuid4()), self.account_id, idempotency_key.strip(), job_type.strip(),
                     encoded, fingerprint, max_attempts, moment, moment, moment),
                )
                row = self._db.execute(
                    "SELECT * FROM tenant_jobs WHERE account_id=? AND idempotency_key=?",
                    (self.account_id, idempotency_key.strip()),
                ).fetchone()
                if row is None or row["payload_fingerprint"] != fingerprint or row["job_type"] != job_type.strip():
                    raise ValueError("idempotency key was already used for a different job payload")
                self._db.execute("COMMIT")
                return self._row(row)
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def get(self, job_id: str) -> TenantJob | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM tenant_jobs WHERE account_id=? AND job_id=?",
                (self.account_id, job_id),
            ).fetchone()
        return self._row(row)

    def claim(self, *, worker_id: str, lease_seconds: int = 60,
              now: datetime | None = None) -> TenantJob | None:
        if not isinstance(worker_id, str) or not worker_id.strip() or len(worker_id) > 128:
            raise ValueError("worker_id must be a non-empty bounded string")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 5 <= lease_seconds <= 3600:
            raise ValueError("lease_seconds must be between 5 and 3600")
        moment = _utc(now or datetime.now(timezone.utc))
        stamp = _stamp(moment)
        expiry = _stamp(moment + timedelta(seconds=lease_seconds))
        token = uuid.uuid4().hex
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                expired = self._db.execute(
                    """SELECT job_id,attempts,max_attempts FROM tenant_jobs
                       WHERE account_id=? AND state='running' AND lease_expires_at_utc<=?""",
                    (self.account_id, stamp),
                ).fetchall()
                for item in expired:
                    state = "failed" if item["attempts"] >= item["max_attempts"] else "queued"
                    self._db.execute(
                        """UPDATE tenant_jobs SET state=?, lease_expires_at_utc=NULL, lease_token=NULL,
                           failure_code=CASE WHEN ?='failed' THEN 'lease_expired_max_attempts' ELSE 'lease_expired' END,
                           updated_at_utc=?, next_attempt_at_utc=?
                           WHERE account_id=? AND job_id=? AND state='running'""",
                        (state, state, stamp, stamp, self.account_id, item["job_id"]),
                    )
                row = self._db.execute(
                    """SELECT * FROM tenant_jobs WHERE account_id=? AND state='queued'
                       AND next_attempt_at_utc<=? ORDER BY created_at_utc,job_id LIMIT 1""",
                    (self.account_id, stamp),
                ).fetchone()
                if row is None:
                    self._db.execute("COMMIT")
                    return None
                changed = self._db.execute(
                    """UPDATE tenant_jobs SET state='running',attempts=attempts+1,
                       lease_expires_at_utc=?,lease_token=?,updated_at_utc=?,failure_code=NULL
                       WHERE account_id=? AND job_id=? AND state='queued'""",
                    (expiry, token, stamp, self.account_id, row["job_id"]),
                ).rowcount
                if changed != 1:
                    raise RuntimeError("job claim lost despite transactional lock")
                claimed = self._db.execute(
                    "SELECT * FROM tenant_jobs WHERE account_id=? AND job_id=?",
                    (self.account_id, row["job_id"]),
                ).fetchone()
                self._db.execute("COMMIT")
                return self._row(claimed)
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def complete(self, job_id: str, *, lease_token: str, now: datetime | None = None) -> TenantJob:
        return self._transition(job_id, "succeeded", lease_token=lease_token, now=now)

    def fail(self, job_id: str, failure_code: str, *, lease_token: str, retry_base_seconds: int = 10,
             now: datetime | None = None) -> TenantJob:
        if not isinstance(failure_code, str) or not failure_code.strip() or len(failure_code) > 100:
            raise ValueError("failure_code must be a non-empty bounded string")
        if isinstance(retry_base_seconds, bool) or not isinstance(retry_base_seconds, int) or not 1 <= retry_base_seconds <= 3600:
            raise ValueError("retry_base_seconds must be between 1 and 3600")
        moment = _utc(now or datetime.now(timezone.utc))
        stamp = _stamp(moment)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT * FROM tenant_jobs WHERE account_id=? AND job_id=?",
                    (self.account_id, job_id),
                ).fetchone()
                if row is None:
                    raise LookupError("job not found for this account")
                if (row["state"] != "running" or not lease_token or
                        row["lease_token"] != lease_token or
                        row["lease_expires_at_utc"] is None or row["lease_expires_at_utc"] <= stamp):
                    raise ValueError("job lease is not owned by this worker or has expired")
                terminal = row["attempts"] >= row["max_attempts"]
                delay = min(retry_base_seconds * (2 ** max(0, row["attempts"] - 1)), 3600)
                next_at = _stamp(moment + timedelta(seconds=delay if not terminal else 0))
                state = "failed" if terminal else "queued"
                self._db.execute(
                    """UPDATE tenant_jobs SET state=?,failure_code=?,lease_expires_at_utc=NULL,lease_token=NULL,
                       updated_at_utc=?,next_attempt_at_utc=? WHERE account_id=? AND job_id=?""",
                    (state, failure_code.strip(), stamp, next_at, self.account_id, job_id),
                )
                updated = self._db.execute(
                    "SELECT * FROM tenant_jobs WHERE account_id=? AND job_id=?",
                    (self.account_id, job_id),
                ).fetchone()
                self._db.execute("COMMIT")
                return self._row(updated)
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def _transition(self, job_id: str, state: str, *, lease_token: str, now: datetime | None = None) -> TenantJob:
        stamp = _stamp(now or datetime.now(timezone.utc))
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                changed = self._db.execute(
                    """UPDATE tenant_jobs SET state=?,updated_at_utc=?,lease_expires_at_utc=NULL,lease_token=NULL
                       WHERE account_id=? AND job_id=? AND state='running' AND lease_token=?
                       AND lease_expires_at_utc>?""",
                    (state, stamp, self.account_id, job_id, lease_token, stamp),
                ).rowcount
                if changed != 1:
                    raise LookupError("running job not found for this account")
                row = self._db.execute(
                    "SELECT * FROM tenant_jobs WHERE account_id=? AND job_id=?",
                    (self.account_id, job_id),
                ).fetchone()
                self._db.execute("COMMIT")
                return self._row(row)
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def cancel(self, job_id: str, *, now: datetime | None = None) -> TenantJob:
        stamp = _stamp(now or datetime.now(timezone.utc))
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                changed = self._db.execute(
                    """UPDATE tenant_jobs SET state='cancelled',updated_at_utc=?,lease_expires_at_utc=NULL,lease_token=NULL
                       WHERE account_id=? AND job_id=? AND state='queued'""",
                    (stamp, self.account_id, job_id),
                ).rowcount
                if changed != 1:
                    raise ValueError("only a queued job can be cancelled")
                row = self._db.execute(
                    "SELECT * FROM tenant_jobs WHERE account_id=? AND job_id=?",
                    (self.account_id, job_id),
                ).fetchone()
                self._db.execute("COMMIT")
                return self._row(row)
            except Exception:
                self._db.execute("ROLLBACK")
                raise


class TenantJobQueueRouter:
    """Route each trusted account to a distinct job database using opaque filenames."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.root, 0o700)
        except OSError:
            pass
        self._queues: dict[str, TenantJobQueue] = {}
        self._lock = threading.RLock()

    def open_account(self, account_id: str) -> TenantJobQueue:
        if not isinstance(account_id, str) or not account_id.strip():
            raise ValueError("trusted account_id must be non-empty")
        account = account_id.strip()
        with self._lock:
            if account not in self._queues:
                digest = hashlib.sha256(account.encode("utf-8")).hexdigest()
                path = self.root / (digest + ".jobs.sqlite3")
                if path.is_symlink():
                    raise PermissionError("job database path must not be a symbolic link")
                self._queues[account] = TenantJobQueue(path, account)
            return self._queues[account]

    def close(self) -> None:
        with self._lock:
            queues = tuple(self._queues.values())
            self._queues.clear()
        for queue in queues:
            queue.close()


JobHandler = Callable[[object, dict], object]


class TenantJobWorker:
    """Execute one claimed job with storage resolved from its trusted account scope."""

    def __init__(self, queue_router: TenantJobQueueRouter, storage_router,
                 handlers: Mapping[str, JobHandler], *, worker_id: str,
                 lease_seconds: int = 120) -> None:
        self.queue_router = queue_router
        self.storage_router = storage_router
        self.handlers = dict(handlers)
        self.worker_id = worker_id
        self.lease_seconds = lease_seconds
        if not worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        if any(not isinstance(key, str) or not callable(value) for key, value in self.handlers.items()):
            raise ValueError("handlers must map job type strings to callables")

    def run_one(self, trusted_account_id: str, *, now: datetime | None = None) -> TenantJob | None:
        """Run one job for an account selected by trusted server-side context."""
        queue = self.queue_router.open_account(trusted_account_id)
        job = queue.claim(worker_id=self.worker_id, lease_seconds=self.lease_seconds, now=now)
        if job is None:
            return None
        handler = self.handlers.get(job.job_type)
        if handler is None:
            return queue.fail(job.job_id, "unsupported_job_type", lease_token=job.lease_token, now=now)
        try:
            account_storage = self.storage_router.open_account(job.account_id)
            handler(account_storage, job.payload)
        except Exception as exc:
            code = getattr(exc, "failure_code", None)
            if not isinstance(code, str) or not code:
                code = type(exc).__name__.lower()[:100] or "job_failed"
            return queue.fail(job.job_id, code, lease_token=job.lease_token, now=now)
        return queue.complete(job.job_id, lease_token=job.lease_token, now=now)
