"""Sanitized scheduler probes and durable, deduplicated operational alert events.

This module evaluates local scheduler telemetry. It does not send notifications or
claim that an external monitoring provider is configured.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import hashlib
import json
import sqlite3
import threading
import uuid
from typing import Callable

from .scheduler_observability import SchedulerHealthSnapshot, SchedulerHealthStore, _stamp, _utc


@dataclass(frozen=True, slots=True)
class SchedulerProbeResult:
    live: bool
    ready: bool
    status: str
    observed_at_utc: str
    last_cycle_at_utc: str | None
    checks: tuple[tuple[str, bool], ...]


class SchedulerHealthProbe:
    """Expose process liveness separately from scheduler readiness."""

    def __init__(self, health_store: SchedulerHealthStore,
                 *, stale_after: timedelta = timedelta(minutes=15)) -> None:
        if not isinstance(stale_after, timedelta) or stale_after <= timedelta(0):
            raise ValueError("stale_after must be a positive timedelta")
        self.health_store = health_store
        self.stale_after = stale_after

    def liveness(self) -> dict[str, bool]:
        # Liveness means this process can answer; it does not imply job progress.
        return {"live": True}

    def readiness(self, *, now: datetime | None = None) -> SchedulerProbeResult:
        snapshot = self.health_store.health_snapshot(now=now, stale_after=self.stale_after)
        ready = snapshot.status == "healthy"
        checks = (
            ("scheduler_cycle_recent", snapshot.status not in ("unknown", "stale")),
            ("scheduler_cycle_successful", snapshot.status == "healthy"),
        )
        return SchedulerProbeResult(
            live=True, ready=ready, status=snapshot.status,
            observed_at_utc=snapshot.observed_at_utc,
            last_cycle_at_utc=snapshot.last_cycle_at_utc, checks=checks,
        )


@dataclass(frozen=True, slots=True)
class SchedulerAlert:
    rule: str
    severity: str
    message: str
    observed_at_utc: str
    deduplication_key: str


class SchedulerAlertEvaluator:
    """Turn aggregate health into bounded, non-sensitive alert findings."""

    def __init__(self, *, stale_after: timedelta = timedelta(minutes=15),
                 consecutive_failures: int = 2, partial_failures: int = 3,
                 lock_contentions: int = 5, cooldown: timedelta = timedelta(minutes=30)) -> None:
        if not isinstance(stale_after, timedelta) or stale_after <= timedelta(0):
            raise ValueError("stale_after must be positive")
        if not isinstance(cooldown, timedelta) or cooldown <= timedelta(0):
            raise ValueError("cooldown must be positive")
        for name, value in (("consecutive_failures", consecutive_failures),
                            ("partial_failures", partial_failures),
                            ("lock_contentions", lock_contentions)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        self.stale_after = stale_after
        self.consecutive_failures = consecutive_failures
        self.partial_failures = partial_failures
        self.lock_contentions = lock_contentions
        self.cooldown = cooldown

    def evaluate(self, snapshot: SchedulerHealthSnapshot, *, now: datetime | None = None) -> tuple[SchedulerAlert, ...]:
        moment = _utc(now or datetime.now(timezone.utc))
        observed = _stamp(moment)
        findings: list[tuple[str, str, str]] = []
        if snapshot.status == "unknown":
            findings.append(("scheduler_never_observed", "critical", "Scheduler has no recorded cycle."))
        elif snapshot.status == "stale":
            findings.append(("scheduler_stale", "critical", "Scheduler cycle telemetry is stale."))
        if snapshot.consecutive_failed_cycles >= self.consecutive_failures:
            findings.append(("scheduler_consecutive_failures", "critical", "Scheduler has repeated failed or partial cycles."))
        if snapshot.partial_cycles_in_window >= self.partial_failures:
            findings.append(("scheduler_partial_failures", "warning", "Scheduler has repeated account-level failures."))
        if snapshot.lock_contentions_in_window >= self.lock_contentions:
            findings.append(("scheduler_lock_contention", "warning", "Scheduler cycle lock contention exceeded its threshold."))
        bucket = int(moment.timestamp() // self.cooldown.total_seconds())
        alerts = []
        for rule, severity, message in findings:
            key = hashlib.sha256(f"{rule}:{bucket}".encode()).hexdigest()
            alerts.append(SchedulerAlert(rule, severity, message, observed, key))
        return tuple(alerts)


class SchedulerAlertEventStore:
    """Append-only SQLite alert outbox; unique keys suppress duplicate findings."""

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
            CREATE TABLE IF NOT EXISTS scheduler_alert_events (
                event_id TEXT PRIMARY KEY,
                deduplication_key TEXT NOT NULL UNIQUE,
                rule TEXT NOT NULL,
                severity TEXT NOT NULL CHECK(severity IN ('warning','critical')),
                message TEXT NOT NULL,
                observed_at_utc TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS scheduler_alert_events_time
                ON scheduler_alert_events(observed_at_utc);
            CREATE TRIGGER IF NOT EXISTS scheduler_alert_events_no_update
                BEFORE UPDATE ON scheduler_alert_events
                BEGIN SELECT RAISE(ABORT,'scheduler alert events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS scheduler_alert_events_no_delete
                BEFORE DELETE ON scheduler_alert_events
                BEGIN SELECT RAISE(ABORT,'scheduler alert events are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def record(self, alert: SchedulerAlert) -> bool:
        """Append once per cooldown key; return False when already recorded."""
        if alert.severity not in ("warning", "critical"):
            raise ValueError("unsupported alert severity")
        if not alert.rule or len(alert.rule) > 100 or not alert.message or len(alert.message) > 240:
            raise ValueError("alert fields are invalid")
        if len(alert.deduplication_key) != 64:
            raise ValueError("deduplication key must be a SHA-256 hex digest")
        try:
            int(alert.deduplication_key, 16)
        except ValueError as exc:
            raise ValueError("deduplication key must be hexadecimal") from exc
        with self._lock:
            cursor = self._db.execute(
                """INSERT OR IGNORE INTO scheduler_alert_events
                   (event_id,deduplication_key,rule,severity,message,observed_at_utc)
                   VALUES(?,?,?,?,?,?)""",
                (uuid.uuid4().hex, alert.deduplication_key, alert.rule,
                 alert.severity, alert.message, alert.observed_at_utc),
            )
            return cursor.rowcount == 1

    def list_events(self, *, limit: int = 100) -> tuple[dict[str, str], ...]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._lock:
            rows = self._db.execute(
                "SELECT rule,severity,message,observed_at_utc FROM scheduler_alert_events "
                "ORDER BY observed_at_utc DESC,event_id DESC LIMIT ?", (limit,)
            ).fetchall()
        return tuple(dict(row) for row in rows)


class SchedulerAlertCycle:
    """Evaluate and persist alerts; notification transport is deliberately injected later."""

    def __init__(self, health_store: SchedulerHealthStore,
                 evaluator: SchedulerAlertEvaluator,
                 event_store: SchedulerAlertEventStore) -> None:
        self.health_store = health_store
        self.evaluator = evaluator
        self.event_store = event_store

    def run(self, *, now: datetime | None = None) -> tuple[SchedulerAlert, ...]:
        moment = _utc(now or datetime.now(timezone.utc))
        snapshot = self.health_store.health_snapshot(now=moment, stale_after=self.evaluator.stale_after)
        alerts = self.evaluator.evaluate(snapshot, now=moment)
        for alert in alerts:
            self.event_store.record(alert)
        return alerts
