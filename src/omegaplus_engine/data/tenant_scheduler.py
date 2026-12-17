"""Tenant-scoped interval schedules with a transactional dispatch outbox.

Account IDs must come from trusted server-side authorization context. This module
stores schedules/outbox per account; it never executes handlers or accepts callables.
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

from .tenant_jobs import TenantJobQueueRouter, _payload, _stamp, _utc


@dataclass(frozen=True, slots=True)
class TenantSchedule:
    schedule_id: str
    account_id: str
    job_type: str
    interval_seconds: int
    payload: dict
    enabled: bool
    next_run_at_utc: str
    created_at_utc: str


class TenantScheduleStore:
    """One account's schedules and dispatch outbox in a dedicated SQLite database."""

    def __init__(self, path: str | Path, account_id: str) -> None:
        if not isinstance(account_id, str) or not account_id.strip() or len(account_id) > 256:
            raise ValueError("account_id must be a non-empty bounded identifier")
        self.account_id = account_id.strip()
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), timeout=30, isolation_level=None,
                                   check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS schedule_identity (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                account_id TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS tenant_schedules (
                schedule_id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL,
                job_type TEXT NOT NULL,
                interval_seconds INTEGER NOT NULL CHECK(interval_seconds BETWEEN 60 AND 2592000),
                payload_json TEXT NOT NULL,
                enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
                next_run_at_utc TEXT NOT NULL,
                created_at_utc TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS tenant_schedules_due
                ON tenant_schedules(enabled,next_run_at_utc);
            CREATE TABLE IF NOT EXISTS schedule_outbox (
                occurrence_key TEXT PRIMARY KEY,
                schedule_id TEXT NOT NULL,
                job_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                due_at_utc TEXT NOT NULL,
                dispatched_at_utc TEXT
            );
        """)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute("SELECT account_id FROM schedule_identity WHERE singleton=1").fetchone()
                if row is None:
                    self._db.execute("INSERT INTO schedule_identity(singleton,account_id) VALUES(1,?)",
                                     (self.account_id,))
                elif row["account_id"] != self.account_id:
                    raise PermissionError("schedule database belongs to another account")
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                self._db.close()
                raise
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def create(self, job_type: str, payload: dict, *, interval_seconds: int,
               first_run_at_utc: datetime, now: datetime | None = None) -> TenantSchedule:
        if not isinstance(job_type, str) or not job_type.strip() or len(job_type) > 200:
            raise ValueError("job_type must be a non-empty bounded string")
        if isinstance(interval_seconds, bool) or not isinstance(interval_seconds, int) or not 60 <= interval_seconds <= 2592000:
            raise ValueError("interval_seconds must be between 60 and 2592000")
        encoded, _ = _payload(payload)
        first = _stamp(first_run_at_utc)
        created = _stamp(now or datetime.now(timezone.utc))
        if _utc(first_run_at_utc) < _utc(now or datetime.now(timezone.utc)):
            raise ValueError("first_run_at_utc must not be in the past")
        schedule_id = str(uuid.uuid4())
        with self._lock:
            self._db.execute(
                """INSERT INTO tenant_schedules
                (schedule_id,account_id,job_type,interval_seconds,payload_json,enabled,next_run_at_utc,created_at_utc)
                VALUES(?,?,?,?,?,1,?,?)""",
                (schedule_id,self.account_id,job_type.strip(),interval_seconds,encoded,first,created),
            )
            return self.get(schedule_id)

    def get(self, schedule_id: str) -> TenantSchedule | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM tenant_schedules WHERE account_id=? AND schedule_id=?",
                (self.account_id,schedule_id),
            ).fetchone()
        if row is None:
            return None
        return TenantSchedule(row["schedule_id"],row["account_id"],row["job_type"],
                              row["interval_seconds"],json.loads(row["payload_json"]),
                              bool(row["enabled"]),row["next_run_at_utc"],row["created_at_utc"])

    def set_enabled(self, schedule_id: str, enabled: bool) -> TenantSchedule:
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be boolean")
        with self._lock:
            changed = self._db.execute(
                "UPDATE tenant_schedules SET enabled=? WHERE account_id=? AND schedule_id=?",
                (int(enabled),self.account_id,schedule_id),
            ).rowcount
        if changed != 1:
            raise LookupError("schedule not found for this account")
        return self.get(schedule_id)

    def materialize_due(self, *, now: datetime | None = None, max_occurrences: int = 100) -> int:
        """Atomically record due occurrences and advance schedules; no queue side effects here."""
        if isinstance(max_occurrences,bool) or not isinstance(max_occurrences,int) or not 1 <= max_occurrences <= 1000:
            raise ValueError("max_occurrences must be between 1 and 1000")
        moment = _utc(now or datetime.now(timezone.utc))
        stamp = _stamp(moment)
        count = 0
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                rows = self._db.execute(
                    """SELECT * FROM tenant_schedules WHERE account_id=? AND enabled=1
                       AND next_run_at_utc<=? ORDER BY next_run_at_utc,schedule_id""",
                    (self.account_id,stamp),
                ).fetchall()
                for row in rows:
                    due = _utc(datetime.fromisoformat(row["next_run_at_utc"].replace("Z","+00:00")))
                    while due <= moment and count < max_occurrences:
                        due_stamp = _stamp(due)
                        occurrence = f'{row["schedule_id"]}:{due_stamp}'
                        self._db.execute(
                            """INSERT OR IGNORE INTO schedule_outbox
                               (occurrence_key,schedule_id,job_type,payload_json,due_at_utc)
                               VALUES(?,?,?,?,?)""",
                            (occurrence,row["schedule_id"],row["job_type"],row["payload_json"],due_stamp),
                        )
                        due += timedelta(seconds=row["interval_seconds"])
                        count += 1
                    self._db.execute(
                        "UPDATE tenant_schedules SET next_run_at_utc=? WHERE account_id=? AND schedule_id=?",
                        (_stamp(due),self.account_id,row["schedule_id"]),
                    )
                    if count >= max_occurrences:
                        break
                self._db.execute("COMMIT")
                return count
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def dispatch_outbox(self, queue_router: TenantJobQueueRouter, *, limit: int = 100,
                        now: datetime | None = None) -> int:
        """Idempotently enqueue pending occurrences, then mark them dispatched."""
        if isinstance(limit,bool) or not isinstance(limit,int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        queue = queue_router.open_account(self.account_id)
        with self._lock:
            rows = self._db.execute(
                """SELECT * FROM schedule_outbox WHERE dispatched_at_utc IS NULL
                   ORDER BY due_at_utc,occurrence_key LIMIT ?""",(limit,)
            ).fetchall()
        sent = 0
        for row in rows:
            queue.enqueue(row["occurrence_key"],row["job_type"],json.loads(row["payload_json"]),now=now)
            with self._lock:
                self._db.execute(
                    """UPDATE schedule_outbox SET dispatched_at_utc=?
                       WHERE occurrence_key=? AND dispatched_at_utc IS NULL""",
                    (_stamp(now or datetime.now(timezone.utc)),row["occurrence_key"]),
                )
            sent += 1
        return sent


class TenantScheduleRouter:
    """Open a schedule store only for a trusted account ID, using opaque filenames."""
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        try:
            os.chmod(self.root,0o700)
        except OSError:
            pass
        self._stores: dict[str,TenantScheduleStore] = {}
        self._lock = threading.RLock()

    def open_account(self, account_id: str) -> TenantScheduleStore:
        if not isinstance(account_id,str) or not account_id.strip():
            raise ValueError("trusted account_id must be non-empty")
        account = account_id.strip()
        with self._lock:
            if account not in self._stores:
                digest = hashlib.sha256(account.encode("utf-8")).hexdigest()
                path = self.root / (digest + ".schedules.sqlite3")
                if path.is_symlink():
                    raise PermissionError("schedule database path must not be a symbolic link")
                self._stores[account] = TenantScheduleStore(path,account)
            return self._stores[account]

    def close(self) -> None:
        with self._lock:
            stores = tuple(self._stores.values())
            self._stores.clear()
        for store in stores:
            store.close()
