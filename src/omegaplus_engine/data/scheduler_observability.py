"""Append-only operational telemetry and health snapshots for scheduler cycles.

Only aggregate counters and stable error codes are recorded. Tenant identifiers,
payloads, tokens and exception messages are deliberately excluded.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os
import sqlite3
import threading
import uuid


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(timezone.utc)


def _stamp(value: datetime) -> str:
    return _utc(value).isoformat(timespec="microseconds").replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class SchedulerHealthSnapshot:
    status: str
    observed_at_utc: str
    last_cycle_at_utc: str | None
    last_success_at_utc: str | None
    consecutive_failed_cycles: int
    cycles_in_window: int
    failed_cycles_in_window: int
    partial_cycles_in_window: int
    lock_contentions_in_window: int
    accounts_processed_in_window: int
    jobs_dispatched_in_window: int
    account_failures_in_window: int


class SchedulerHealthStore:
    """Durable append-only aggregate event store for one scheduler deployment."""

    def __init__(self, database_path: str | Path) -> None:
        self.path = Path(database_path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), timeout=30, isolation_level=None,
                                   check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS scheduler_health_events (
                event_id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL CHECK(event_type IN
                    ('cycle_completed','cycle_failed','lock_contention')),
                occurred_at_utc TEXT NOT NULL,
                duration_ms INTEGER,
                accounts_seen INTEGER NOT NULL DEFAULT 0,
                accounts_failed INTEGER NOT NULL DEFAULT 0,
                jobs_dispatched INTEGER NOT NULL DEFAULT 0,
                error_code TEXT
            );
            CREATE INDEX IF NOT EXISTS scheduler_health_events_time
                ON scheduler_health_events(occurred_at_utc,event_type);
            CREATE TRIGGER IF NOT EXISTS scheduler_health_events_no_update
                BEFORE UPDATE ON scheduler_health_events
                BEGIN SELECT RAISE(ABORT,'scheduler health events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS scheduler_health_events_no_delete
                BEFORE DELETE ON scheduler_health_events
                BEGIN SELECT RAISE(ABORT,'scheduler health events are append-only'); END;
        """)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _append(self, event_type: str, occurred_at: datetime, *,
                duration_ms: int | None = None, accounts_seen: int = 0,
                accounts_failed: int = 0, jobs_dispatched: int = 0,
                error_code: str | None = None) -> None:
        if duration_ms is not None and (isinstance(duration_ms, bool) or not isinstance(duration_ms, int) or duration_ms < 0):
            raise ValueError("duration_ms must be a non-negative integer")
        for name, value in (("accounts_seen", accounts_seen),
                            ("accounts_failed", accounts_failed),
                            ("jobs_dispatched", jobs_dispatched)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if accounts_failed > accounts_seen:
            raise ValueError("accounts_failed cannot exceed accounts_seen")
        if error_code is not None and (not isinstance(error_code, str) or not error_code.strip() or len(error_code) > 80):
            raise ValueError("error_code must be a bounded non-empty code")
        with self._lock:
            self._db.execute(
                """INSERT INTO scheduler_health_events
                   (event_id,event_type,occurred_at_utc,duration_ms,accounts_seen,
                    accounts_failed,jobs_dispatched,error_code)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (uuid.uuid4().hex,event_type,_stamp(occurred_at),duration_ms,
                 accounts_seen,accounts_failed,jobs_dispatched,error_code),
            )

    def record_cycle(self, report, *, finished_at: datetime | None = None,
                     duration_ms: int | None = None) -> None:
        """Record aggregate result from a SchedulerCycleReport; never stores tenant IDs."""
        self._append(
            "cycle_completed", finished_at or datetime.now(timezone.utc),
            duration_ms=duration_ms, accounts_seen=report.accounts_seen,
            accounts_failed=report.accounts_failed, jobs_dispatched=report.jobs_dispatched,
        )

    def record_cycle_failure(self, error_code: str, *, occurred_at: datetime | None = None,
                             duration_ms: int | None = None) -> None:
        self._append("cycle_failed", occurred_at or datetime.now(timezone.utc),
                     duration_ms=duration_ms, error_code=error_code)

    def record_lock_contention(self, *, occurred_at: datetime | None = None) -> None:
        self._append("lock_contention", occurred_at or datetime.now(timezone.utc))

    def health_snapshot(self, *, now: datetime | None = None,
                        window: timedelta = timedelta(hours=24),
                        stale_after: timedelta = timedelta(minutes=15)) -> SchedulerHealthSnapshot:
        moment = _utc(now or datetime.now(timezone.utc))
        if not isinstance(window, timedelta) or window <= timedelta(0):
            raise ValueError("window must be a positive timedelta")
        if not isinstance(stale_after, timedelta) or stale_after <= timedelta(0):
            raise ValueError("stale_after must be a positive timedelta")
        cutoff = _stamp(moment - window)
        with self._lock:
            rows = self._db.execute(
                """SELECT * FROM scheduler_health_events
                   WHERE occurred_at_utc>=? AND occurred_at_utc<=?
                   ORDER BY occurred_at_utc,event_id""",
                (cutoff,_stamp(moment)),
            ).fetchall()
            recent_cycles = self._db.execute(
                """SELECT * FROM scheduler_health_events
                   WHERE event_type IN ('cycle_completed','cycle_failed')
                   ORDER BY occurred_at_utc DESC,event_id DESC LIMIT 1000"""
            ).fetchall()
            last_success_row = self._db.execute(
                """SELECT occurred_at_utc FROM scheduler_health_events
                   WHERE event_type='cycle_completed' AND accounts_failed=0
                   ORDER BY occurred_at_utc DESC,event_id DESC LIMIT 1"""
            ).fetchone()
        cycles = [row for row in rows if row["event_type"] in ("cycle_completed","cycle_failed")]
        last = recent_cycles[0] if recent_cycles else None
        consecutive = 0
        for row in recent_cycles:
            if row["event_type"] == "cycle_failed" or row["accounts_failed"] > 0:
                consecutive += 1
            else:
                break
        last_at = last["occurred_at_utc"] if last else None
        success_at = last_success_row["occurred_at_utc"] if last_success_row else None
        if last is None:
            status = "unknown"
        elif moment - _utc(datetime.fromisoformat(last_at.replace("Z","+00:00"))) > stale_after:
            status = "stale"
        elif last["event_type"] == "cycle_failed" or last["accounts_failed"] > 0:
            status = "degraded"
        else:
            status = "healthy"
        return SchedulerHealthSnapshot(
            status=status, observed_at_utc=_stamp(moment), last_cycle_at_utc=last_at,
            last_success_at_utc=success_at, consecutive_failed_cycles=consecutive,
            cycles_in_window=len(cycles),
            failed_cycles_in_window=sum(row["event_type"] == "cycle_failed" for row in cycles),
            partial_cycles_in_window=sum(row["event_type"] == "cycle_completed" and row["accounts_failed"] > 0 for row in cycles),
            lock_contentions_in_window=sum(row["event_type"] == "lock_contention" for row in rows),
            accounts_processed_in_window=sum(row["accounts_seen"] for row in cycles),
            jobs_dispatched_in_window=sum(row["jobs_dispatched"] for row in cycles),
            account_failures_in_window=sum(row["accounts_failed"] for row in cycles),
        )
