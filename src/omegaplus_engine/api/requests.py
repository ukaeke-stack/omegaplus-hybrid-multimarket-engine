"""Deterministic forecast-request lifecycle and idempotency registry.

The registry is a local reference implementation for contract tests. It is not
a production queue, distributed lock, or HTTP persistence service.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import sqlite3
import threading
from typing import Any, Mapping
from uuid import uuid4

_STATES = {"queued", "running", "completed", "abstained", "failed", "cancelled"}
_TERMINAL = {"completed", "abstained", "failed", "cancelled"}
_TRANSITIONS = {
    "queued": {"running", "abstained", "failed", "cancelled"},
    "running": {"completed", "abstained", "failed", "cancelled"},
    "completed": set(),
    "abstained": set(),
    "failed": set(),
    "cancelled": set(),
}


def _utc(value: datetime, field: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _required(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be non-empty")
    return value.strip()


@dataclass(frozen=True, slots=True)
class ForecastRequest:
    request_id: str
    idempotency_key: str
    request_fingerprint: str
    match_id: str
    market_ids: tuple[str, ...]
    purpose: str
    as_of_utc: str
    status: str
    created_at_utc: str
    updated_at_utc: str
    reason_code: str | None = None
    reason_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "status": self.status,
            "match_id": self.match_id,
            "market_ids": list(self.market_ids),
            "purpose": self.purpose,
            "as_of_utc": self.as_of_utc,
            "created_at_utc": self.created_at_utc,
            "updated_at_utc": self.updated_at_utc,
            "reason": (
                {"code": self.reason_code, "message": self.reason_message}
                if self.reason_code is not None else None
            ),
        }


class IdempotencyConflict(ValueError):
    """An idempotency key was reused for a different canonical request."""


class FixtureStateChanged(ValueError):
    """Fixture eligibility changed after request acceptance."""


class ForecastRequestRegistry:
    """Thread-safe SQLite request ledger with append-only lifecycle events."""

    def __init__(self, database: str = ":memory:") -> None:
        self._db = sqlite3.connect(database, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS forecast_requests (
                request_id TEXT PRIMARY KEY,
                idempotency_key TEXT NOT NULL UNIQUE,
                request_fingerprint TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN
                    ('queued','running','completed','abstained','failed','cancelled')),
                created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL,
                reason_code TEXT,
                reason_message TEXT
            );
            CREATE TABLE IF NOT EXISTS forecast_request_events (
                event_id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL REFERENCES forecast_requests(request_id),
                status TEXT NOT NULL CHECK(status IN
                    ('queued','running','completed','abstained','failed','cancelled')),
                occurred_at_utc TEXT NOT NULL,
                reason_code TEXT,
                reason_message TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_forecast_request_events
                ON forecast_request_events(request_id, occurred_at_utc, event_id);
            CREATE TRIGGER IF NOT EXISTS forecast_request_events_no_update
                BEFORE UPDATE ON forecast_request_events
                BEGIN SELECT RAISE(ABORT, 'request events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS forecast_request_events_no_delete
                BEFORE DELETE ON forecast_request_events
                BEGIN SELECT RAISE(ABORT, 'request events are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @staticmethod
    def _fingerprint(payload: Mapping[str, Any]) -> str:
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def create(
        self,
        *,
        idempotency_key: str,
        match_id: str,
        market_ids: tuple[str, ...] | list[str],
        purpose: str,
        as_of_utc: datetime,
        fixture_eligible: bool,
        created_at_utc: datetime,
    ) -> ForecastRequest:
        key = _required(idempotency_key, "idempotency_key")
        match = _required(match_id, "match_id")
        if not isinstance(market_ids, (tuple, list)) or not market_ids:
            raise ValueError("market_ids must be a non-empty list")
        normalized_markets = tuple(_required(item, "market_id") for item in market_ids)
        if len(set(normalized_markets)) != len(normalized_markets):
            raise ValueError("market_ids must not contain duplicates")
        as_of = _utc(as_of_utc, "as_of_utc")
        created = _utc(created_at_utc, "created_at_utc")
        if not isinstance(fixture_eligible, bool):
            raise ValueError("fixture_eligible must be an explicit boolean")
        if not fixture_eligible:
            raise FixtureStateChanged("fixture is not verified, fresh, and scheduled")
        payload = {
            "match_id": match,
            "market_ids": list(normalized_markets),
            "purpose": purpose,
            "as_of_utc": as_of,
        }
        fingerprint = self._fingerprint(payload)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                existing = self._db.execute(
                    "SELECT * FROM forecast_requests WHERE idempotency_key = ?", (key,)
                ).fetchone()
                if existing is not None:
                    if existing["request_fingerprint"] != fingerprint:
                        raise IdempotencyConflict(
                            "idempotency key was already used with a different request"
                        )
                    self._db.execute("COMMIT")
                    return self._from_row(existing)
                if purpose != "research":
                    raise ValueError("purpose must be research until serving is approved")
                request_id = "request_" + uuid4().hex
                self._db.execute(
                    "INSERT INTO forecast_requests VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL)",
                    (request_id, key, fingerprint,
                     json.dumps(payload, sort_keys=True, separators=(",", ":")),
                     "queued", created, created),
                )
                self._append_event(request_id, "queued", created, None, None)
                row = self._db.execute(
                    "SELECT * FROM forecast_requests WHERE request_id = ?", (request_id,)
                ).fetchone()
                self._db.execute("COMMIT")
                return self._from_row(row)
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def transition(
        self,
        request_id: str,
        status: str,
        *,
        occurred_at_utc: datetime,
        fixture_eligible: bool | None = None,
        reason_code: str | None = None,
        reason_message: str | None = None,
    ) -> ForecastRequest:
        request = _required(request_id, "request_id")
        if status not in _STATES:
            raise ValueError("unsupported forecast request status")
        occurred = _utc(occurred_at_utc, "occurred_at_utc")
        if (reason_code is None) != (reason_message is None):
            raise ValueError("reason_code and reason_message must be supplied together")
        if reason_code is not None:
            reason_code = _required(reason_code, "reason_code")
            reason_message = _required(reason_message, "reason_message")
        if status in {"abstained", "failed", "cancelled"} and reason_code is None:
            raise ValueError(f"{status} transitions require a structured reason")
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT * FROM forecast_requests WHERE request_id = ?", (request,)
                ).fetchone()
                if row is None:
                    raise KeyError(f"unknown request_id: {request}")
                previous = row["status"]
                if status not in _TRANSITIONS[previous]:
                    raise ValueError(f"invalid request transition: {previous} -> {status}")
                if previous == "queued" and status == "running" and fixture_eligible is not True:
                    raise FixtureStateChanged(
                        "fixture eligibility changed after request acceptance; refresh and retry"
                    )
                if status == "running" and fixture_eligible is False:
                    raise FixtureStateChanged(
                        "fixture eligibility changed before execution"
                    )
                if occurred < row["updated_at_utc"]:
                    raise ValueError("request event timestamps must be non-decreasing")
                self._db.execute(
                    "UPDATE forecast_requests SET status = ?, updated_at_utc = ?, "
                    "reason_code = ?, reason_message = ? WHERE request_id = ?",
                    (status, occurred, reason_code, reason_message, request),
                )
                self._append_event(request, status, occurred, reason_code, reason_message)
                updated = self._db.execute(
                    "SELECT * FROM forecast_requests WHERE request_id = ?", (request,)
                ).fetchone()
                self._db.execute("COMMIT")
                return self._from_row(updated)
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def get(self, request_id: str) -> ForecastRequest:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM forecast_requests WHERE request_id = ?", (request_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"unknown request_id: {request_id}")
            return self._from_row(row)

    def events(self, request_id: str) -> tuple[dict[str, Any], ...]:
        with self._lock:
            rows = self._db.execute(
                "SELECT status, occurred_at_utc, reason_code, reason_message "
                "FROM forecast_request_events WHERE request_id = ? ORDER BY rowid",
                (request_id,),
            ).fetchall()
            if not rows:
                raise KeyError(f"unknown request_id: {request_id}")
            return tuple(dict(row) for row in rows)

    def _append_event(
        self, request_id: str, status: str, occurred: str,
        reason_code: str | None, reason_message: str | None,
    ) -> None:
        event_id = hashlib.sha256(
            f"{request_id}|{status}|{occurred}|{reason_code}|{reason_message}".encode()
        ).hexdigest()
        self._db.execute(
            "INSERT INTO forecast_request_events VALUES (?, ?, ?, ?, ?, ?)",
            (event_id, request_id, status, occurred, reason_code, reason_message),
        )

    @staticmethod
    def _from_row(row: sqlite3.Row) -> ForecastRequest:
        payload = json.loads(row["payload_json"])
        return ForecastRequest(
            request_id=row["request_id"],
            idempotency_key=row["idempotency_key"],
            request_fingerprint=row["request_fingerprint"],
            match_id=payload["match_id"],
            market_ids=tuple(payload["market_ids"]),
            purpose=payload["purpose"],
            as_of_utc=payload["as_of_utc"],
            status=row["status"],
            created_at_utc=row["created_at_utc"],
            updated_at_utc=row["updated_at_utc"],
            reason_code=row["reason_code"],
            reason_message=row["reason_message"],
        )
