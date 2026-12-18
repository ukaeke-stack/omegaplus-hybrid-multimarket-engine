"""Independent durable journal for safety changes that could not be confirmed."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import sqlite3
import threading


def _utc(value: datetime) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("occurred_at_utc must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _required(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty")
    return value.strip()


class SafetyIncidentJournal:
    """Append-only incident history stored separately from the eligibility database."""

    def __init__(self, database: str, *, lock_timeout_seconds: float = 2.0) -> None:
        if not isinstance(database, str) or not database.strip() or database == ":memory:":
            raise ValueError("journal requires a separate durable database file")
        if (isinstance(lock_timeout_seconds, bool)
                or not isinstance(lock_timeout_seconds, (int, float))
                or not math.isfinite(lock_timeout_seconds) or lock_timeout_seconds < 0):
            raise ValueError("lock_timeout_seconds must be finite and non-negative")
        self.database = database
        self._lock = threading.RLock()
        self._db = sqlite3.connect(database, timeout=float(lock_timeout_seconds),
                                   check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA synchronous = FULL")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS safety_incident_events (
                sequence_id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL UNIQUE, incident_id TEXT NOT NULL,
                event_type TEXT NOT NULL CHECK(event_type IN (
                    'state_change_unconfirmed', 'operator_resolved')),
                market_id TEXT NOT NULL, requested_state TEXT NOT NULL,
                reason TEXT NOT NULL, actor TEXT NOT NULL, source_database TEXT NOT NULL,
                error_type TEXT, error_message TEXT, attempt_count INTEGER,
                occurred_at_utc TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_safety_incidents_order
                ON safety_incident_events(incident_id, sequence_id);
            CREATE TRIGGER IF NOT EXISTS safety_incidents_no_update
                BEFORE UPDATE ON safety_incident_events
                BEGIN SELECT RAISE(ABORT, 'safety incident events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS safety_incidents_no_delete
                BEFORE DELETE ON safety_incident_events
                BEGIN SELECT RAISE(ABORT, 'safety incident events are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def record_unconfirmed(self, *, market_id: str, requested_state: str, reason: str,
                           actor: str, source_database: str, error: BaseException,
                           attempt_count: int, occurred_at_utc: datetime) -> dict:
        """Record a failed state-change request; never imply the requested state succeeded."""
        market = _required(market_id, "market_id")
        state = _required(requested_state, "requested_state")
        why = _required(reason, "reason")
        who = _required(actor, "actor")
        source = _required(source_database, "source_database")
        if not isinstance(error, BaseException):
            raise ValueError("error must be an exception")
        if isinstance(attempt_count, bool) or not isinstance(attempt_count, int) or attempt_count < 1:
            raise ValueError("attempt_count must be a positive integer")
        occurred = _utc(occurred_at_utc)
        payload = {
            "market_id": market, "requested_state": state, "reason": why, "actor": who,
            "source_database": source, "error_type": type(error).__name__,
            "error_message": str(error)[:2000], "attempt_count": attempt_count,
            "occurred_at_utc": occurred,
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        incident_id = "safety_incident_" + hashlib.sha256(encoded.encode()).hexdigest()[:32]
        event_id = incident_id + "_opened"
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                existing = self._db.execute(
                    "SELECT * FROM safety_incident_events WHERE event_id = ?", (event_id,)
                ).fetchone()
                if existing is not None:
                    self._db.execute("COMMIT")
                    return {**dict(existing), "status": "unconfirmed"}
                self._db.execute("""
                    INSERT INTO safety_incident_events
                    (event_id, incident_id, event_type, market_id, requested_state, reason,
                     actor, source_database, error_type, error_message, attempt_count, occurred_at_utc)
                    VALUES (?, ?, 'state_change_unconfirmed', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (event_id, incident_id, market, state, why, who, source,
                      payload["error_type"], payload["error_message"], attempt_count, occurred))
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return {"event_id": event_id, "incident_id": incident_id, **payload,
                "status": "unconfirmed"}

    def resolve(self, incident_id: str, *, actor: str, resolution: str,
                occurred_at_utc: datetime) -> dict:
        """Append an operator resolution while preserving the original incident."""
        incident = _required(incident_id, "incident_id")
        who = _required(actor, "actor")
        outcome = _required(resolution, "resolution")
        occurred = _utc(occurred_at_utc)
        payload = {"incident_id": incident, "actor": who, "resolution": outcome,
                   "occurred_at_utc": occurred}
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        event_id = "safety_resolution_" + hashlib.sha256(encoded.encode()).hexdigest()[:32]
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                opened = self._db.execute(
                    "SELECT market_id, requested_state, source_database FROM safety_incident_events "
                    "WHERE incident_id = ? AND event_type = 'state_change_unconfirmed' LIMIT 1",
                    (incident,)).fetchone()
                if opened is None:
                    raise LookupError("unknown safety incident")
                existing = self._db.execute(
                    "SELECT * FROM safety_incident_events WHERE event_id = ?", (event_id,)
                ).fetchone()
                if existing is not None:
                    self._db.execute("COMMIT")
                    return {**dict(existing), "status": "resolved"}
                latest = self._db.execute(
                    "SELECT event_type FROM safety_incident_events WHERE incident_id = ? "
                    "ORDER BY sequence_id DESC LIMIT 1", (incident,)).fetchone()
                if latest["event_type"] == "operator_resolved":
                    raise PermissionError("safety incident is already resolved")
                self._db.execute("""
                    INSERT INTO safety_incident_events
                    (event_id, incident_id, event_type, market_id, requested_state, reason,
                     actor, source_database, occurred_at_utc)
                    VALUES (?, ?, 'operator_resolved', ?, ?, ?, ?, ?, ?)
                """, (event_id, incident, opened["market_id"], opened["requested_state"],
                      outcome, who, opened["source_database"], occurred))
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return {"event_id": event_id, **payload, "status": "resolved"}

    def get_incident(self, incident_id: str) -> dict | None:
        incident = _required(incident_id, "incident_id")
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM safety_incident_events WHERE incident_id = ? ORDER BY sequence_id",
                (incident,)).fetchall()
        if not rows:
            return None
        events = [dict(row) for row in rows]
        return {"incident_id": incident, "events": events,
                "status": "resolved" if events[-1]["event_type"] == "operator_resolved" else "unresolved"}

    def list_unresolved(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute("""
                SELECT e.* FROM safety_incident_events e
                WHERE e.event_type = 'state_change_unconfirmed'
                  AND NOT EXISTS (SELECT 1 FROM safety_incident_events r
                    WHERE r.incident_id = e.incident_id AND r.event_type = 'operator_resolved')
                ORDER BY e.sequence_id
            """).fetchall()
        return [dict(row) for row in rows]
