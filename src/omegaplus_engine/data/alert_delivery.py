"""Retryable alert delivery outbox with lease fencing and injected transport.

Delivery is at-least-once: the notifier must honor the supplied idempotency key
because a process can crash after remote acceptance but before local acknowledgement.
No provider credentials or tenant-specific payloads are persisted here.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import hashlib
import json
import os
import sqlite3
import threading
import uuid
from typing import Protocol

from .scheduler_monitoring import SchedulerAlertEventStore
from .scheduler_observability import _stamp, _utc


@dataclass(frozen=True, slots=True)
class AlertDelivery:
    delivery_id: str
    alert_event_id: str
    idempotency_key: str
    rule: str
    severity: str
    message: str
    attempt: int
    lease_token: str
    lease_expires_at_utc: str


class AlertNotifier(Protocol):
    """Provider adapter; must use idempotency_key to deduplicate remote sends."""
    def send(self, *, idempotency_key: str, severity: str,
             message: str, rule: str) -> None: ...


class AlertDeliveryOutbox:
    """Durable delivery queue sourced from sanitized scheduler alert events."""

    def __init__(self, database_path: str | Path, *, max_attempts: int = 8,
                 base_backoff: timedelta = timedelta(seconds=30),
                 max_backoff: timedelta = timedelta(hours=1),
                 lease_duration: timedelta = timedelta(minutes=2)) -> None:
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or not 1 <= max_attempts <= 20:
            raise ValueError("max_attempts must be between 1 and 20")
        for name, value in (("base_backoff", base_backoff),
                            ("max_backoff", max_backoff),
                            ("lease_duration", lease_duration)):
            if not isinstance(value, timedelta) or value <= timedelta(0):
                raise ValueError(f"{name} must be positive")
        if max_backoff < base_backoff:
            raise ValueError("max_backoff cannot be less than base_backoff")
        self.path = Path(database_path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.max_attempts = max_attempts
        self.base_backoff = base_backoff
        self.max_backoff = max_backoff
        self.lease_duration = lease_duration
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), timeout=30, isolation_level=None,
                                   check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS alert_delivery_outbox (
                delivery_id TEXT PRIMARY KEY,
                alert_event_id TEXT NOT NULL UNIQUE,
                idempotency_key TEXT NOT NULL UNIQUE,
                rule TEXT NOT NULL,
                severity TEXT NOT NULL CHECK(severity IN ('warning','critical')),
                message TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('pending','sending','sent','dead')),
                attempt INTEGER NOT NULL DEFAULT 0,
                next_attempt_at_utc TEXT NOT NULL,
                lease_token TEXT,
                lease_expires_at_utc TEXT,
                last_error_code TEXT,
                created_at_utc TEXT NOT NULL,
                sent_at_utc TEXT
            );
            CREATE INDEX IF NOT EXISTS alert_delivery_due
                ON alert_delivery_outbox(state,next_attempt_at_utc);
            CREATE TRIGGER IF NOT EXISTS alert_delivery_identity_immutable
                BEFORE UPDATE OF alert_event_id,idempotency_key,rule,severity,message,created_at_utc
                ON alert_delivery_outbox
                BEGIN SELECT RAISE(ABORT,'alert delivery identity is immutable'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def enqueue_from_alert_store(self, store: SchedulerAlertEventStore,
                                 *, now: datetime | None = None) -> int:
        """Copy alert events into the outbox idempotently; no provider data is accepted."""
        moment = _utc(now or datetime.now(timezone.utc))
        with store._lock:
            rows = store._db.execute(
                "SELECT event_id,deduplication_key,rule,severity,message,observed_at_utc "
                "FROM scheduler_alert_events ORDER BY observed_at_utc,event_id"
            ).fetchall()
        inserted = 0
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                for row in rows:
                    cursor = self._db.execute(
                        """INSERT OR IGNORE INTO alert_delivery_outbox
                           (delivery_id,alert_event_id,idempotency_key,rule,severity,message,
                            state,attempt,next_attempt_at_utc,created_at_utc)
                           VALUES(?,?,?,?,?,?,'pending',0,?,?)""",
                        (uuid.uuid4().hex,row["event_id"],row["deduplication_key"],
                         row["rule"],row["severity"],row["message"],_stamp(moment),
                         row["observed_at_utc"]),
                    )
                    inserted += cursor.rowcount
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return inserted

    def claim(self, *, now: datetime | None = None, limit: int = 20) -> tuple[AlertDelivery, ...]:
        moment = _utc(now or datetime.now(timezone.utc))
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        expiry = moment + self.lease_duration
        claimed: list[AlertDelivery] = []
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                rows = self._db.execute(
                    """SELECT * FROM alert_delivery_outbox
                       WHERE (state='pending' AND next_attempt_at_utc<=?)
                          OR (state='sending' AND lease_expires_at_utc<=?)
                       ORDER BY next_attempt_at_utc,delivery_id LIMIT ?""",
                    (_stamp(moment),_stamp(moment),limit),
                ).fetchall()
                for row in rows:
                    if row["attempt"] >= self.max_attempts:
                        self._db.execute(
                            "UPDATE alert_delivery_outbox SET state='dead',lease_token=NULL,"
                            "lease_expires_at_utc=NULL,last_error_code=COALESCE(last_error_code,'attempt_limit') "
                            "WHERE delivery_id=?", (row["delivery_id"],)
                        )
                        continue
                    token = uuid.uuid4().hex
                    attempt = row["attempt"] + 1
                    self._db.execute(
                        """UPDATE alert_delivery_outbox SET state='sending',attempt=?,
                           lease_token=?,lease_expires_at_utc=? WHERE delivery_id=?""",
                        (attempt,token,_stamp(expiry),row["delivery_id"]),
                    )
                    claimed.append(AlertDelivery(
                        delivery_id=row["delivery_id"],alert_event_id=row["alert_event_id"],
                        idempotency_key=row["idempotency_key"],rule=row["rule"],
                        severity=row["severity"],message=row["message"],attempt=attempt,
                        lease_token=token,lease_expires_at_utc=_stamp(expiry),
                    ))
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return tuple(claimed)

    def acknowledge(self, delivery: AlertDelivery, *, now: datetime | None = None) -> bool:
        moment = _utc(now or datetime.now(timezone.utc))
        with self._lock:
            cursor = self._db.execute(
                """UPDATE alert_delivery_outbox SET state='sent',sent_at_utc=?,
                   lease_token=NULL,lease_expires_at_utc=NULL,last_error_code=NULL
                   WHERE delivery_id=? AND state='sending' AND lease_token=?
                     AND lease_expires_at_utc>?""",
                (_stamp(moment),delivery.delivery_id,delivery.lease_token,_stamp(moment)),
            )
            return cursor.rowcount == 1

    def reject(self, delivery: AlertDelivery, error_code: str, *,
               now: datetime | None = None) -> bool:
        moment = _utc(now or datetime.now(timezone.utc))
        if not isinstance(error_code, str) or not error_code.strip() or len(error_code) > 80:
            raise ValueError("error_code must be a bounded stable code")
        if any(ord(ch) < 32 for ch in error_code):
            raise ValueError("error_code contains control characters")
        delay = min(self.base_backoff.total_seconds() * (2 ** (delivery.attempt - 1)),
                    self.max_backoff.total_seconds())
        next_at = moment + timedelta(seconds=delay)
        terminal = delivery.attempt >= self.max_attempts
        with self._lock:
            cursor = self._db.execute(
                """UPDATE alert_delivery_outbox SET state=?,next_attempt_at_utc=?,
                   lease_token=NULL,lease_expires_at_utc=NULL,last_error_code=?
                   WHERE delivery_id=? AND state='sending' AND lease_token=?
                     AND lease_expires_at_utc>?""",
                ("dead" if terminal else "pending",_stamp(next_at),error_code,
                 delivery.delivery_id,delivery.lease_token,_stamp(moment)),
            )
            return cursor.rowcount == 1

    def counts(self) -> dict[str, int]:
        with self._lock:
            rows = self._db.execute(
                "SELECT state,COUNT(*) AS total FROM alert_delivery_outbox GROUP BY state"
            ).fetchall()
        result = {"pending":0,"sending":0,"sent":0,"dead":0}
        result.update({row["state"]:row["total"] for row in rows})
        return result


class AlertDeliveryWorker:
    """Send claimed alerts via injected transport, respecting lease fencing."""

    def __init__(self, outbox: AlertDeliveryOutbox, notifier: AlertNotifier) -> None:
        self.outbox = outbox
        self.notifier = notifier

    def run_once(self, *, now: datetime | None = None, limit: int = 20) -> dict[str, int]:
        moment = _utc(now or datetime.now(timezone.utc))
        claimed = self.outbox.claim(now=moment, limit=limit)
        sent = failed = stale = 0
        for item in claimed:
            try:
                self.notifier.send(
                    idempotency_key=item.idempotency_key, severity=item.severity,
                    message=item.message, rule=item.rule,
                )
            except Exception as exc:
                code = type(exc).__name__.lower()[:80] or "delivery_error"
                if self.outbox.reject(item, code, now=moment):
                    failed += 1
                else:
                    stale += 1
            else:
                if self.outbox.acknowledge(item, now=moment):
                    sent += 1
                else:
                    stale += 1
        return {"claimed":len(claimed),"sent":sent,"failed":failed,"stale_lease":stale}
