"""Persistent paper-only order preparation and lifecycle ledger.

No bookmaker transport, account access, or live order submission is provided.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from omegaplus_engine.odds.ledger import OddsQuoteLedger


def _decimal(value: Decimal | str | int | float, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite positive decimal")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field} must be a finite positive decimal") from None
    if not result.is_finite() or result <= 0:
        raise ValueError(f"{field} must be a finite positive decimal")
    return result


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class PaperOrderRequest:
    idempotency_key: str
    portfolio_id: str
    quote_id: str
    requested_stake: Decimal
    expected_decimal_odds: Decimal
    requested_at_utc: datetime
    max_quote_age: timedelta = timedelta(seconds=60)
    max_price_drift_fraction: Decimal = Decimal("0.02")

    def __post_init__(self) -> None:
        for field in ("idempotency_key", "portfolio_id", "quote_id"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        object.__setattr__(self, "requested_stake", _decimal(self.requested_stake, "requested_stake"))
        object.__setattr__(self, "expected_decimal_odds", _decimal(self.expected_decimal_odds, "expected_decimal_odds"))
        object.__setattr__(self, "requested_at_utc", _utc(self.requested_at_utc, "requested_at_utc"))
        if not isinstance(self.max_quote_age, timedelta) or self.max_quote_age.total_seconds() <= 0:
            raise ValueError("max_quote_age must be a positive timedelta")
        drift = _decimal(self.max_price_drift_fraction, "max_price_drift_fraction")
        if drift > 1:
            raise ValueError("max_price_drift_fraction cannot exceed 1")
        object.__setattr__(self, "max_price_drift_fraction", drift)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS paper_orders (
 order_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE,
 portfolio_id TEXT NOT NULL, request_json TEXT NOT NULL, result_json TEXT NOT NULL,
 created_at_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_order_events (
 event_id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES paper_orders(order_id),
 status TEXT NOT NULL, occurred_at_utc TEXT NOT NULL, event_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_paper_order_events_order
 ON paper_order_events(order_id, occurred_at_utc, event_id);
CREATE TRIGGER IF NOT EXISTS paper_orders_no_update BEFORE UPDATE ON paper_orders
 BEGIN SELECT RAISE(ABORT, 'paper orders are append-only'); END;
CREATE TRIGGER IF NOT EXISTS paper_orders_no_delete BEFORE DELETE ON paper_orders
 BEGIN SELECT RAISE(ABORT, 'paper orders are append-only'); END;
CREATE TRIGGER IF NOT EXISTS paper_order_events_no_update BEFORE UPDATE ON paper_order_events
 BEGIN SELECT RAISE(ABORT, 'paper order events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS paper_order_events_no_delete BEFORE DELETE ON paper_order_events
 BEGIN SELECT RAISE(ABORT, 'paper order events are append-only'); END;
"""


class PaperExecutionLedger:
    """Append-only paper order requests and lifecycle events."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self.database = str(database)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(
            self.database, check_same_thread=False, isolation_level=None
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA busy_timeout = 5000")
        if self.database != ":memory:":
            self._connection.execute("PRAGMA journal_mode = WAL")
        self._connection.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    @staticmethod
    def _request_record(request: PaperOrderRequest) -> dict[str, Any]:
        return {
            "idempotency_key": request.idempotency_key,
            "portfolio_id": request.portfolio_id,
            "quote_id": request.quote_id,
            "requested_stake": str(request.requested_stake),
            "expected_decimal_odds": str(request.expected_decimal_odds),
            "requested_at_utc": _iso(request.requested_at_utc),
            "max_quote_age_seconds": request.max_quote_age.total_seconds(),
            "max_price_drift_fraction": str(request.max_price_drift_fraction),
        }

    def submit(
        self,
        quote_ledger: OddsQuoteLedger,
        request: PaperOrderRequest,
        *,
        available_balance: Decimal | str | int | float,
    ) -> dict[str, Any]:
        """Record a paper-only preflight result; never contacts a bookmaker."""
        if not isinstance(quote_ledger, OddsQuoteLedger) or not isinstance(request, PaperOrderRequest):
            raise ValueError("quote_ledger and request must use their typed contracts")
        balance = _decimal(available_balance, "available_balance")
        request_record = self._request_record(request)
        request_json = json.dumps(request_record, sort_keys=True, separators=(",", ":"))
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                existing = self._connection.execute(
                    "SELECT request_json, result_json FROM paper_orders WHERE idempotency_key = ?",
                    (request.idempotency_key,),
                ).fetchone()
                if existing is not None:
                    if existing["request_json"] != request_json:
                        raise ValueError("idempotency_key reused with different paper order request")
                    self._connection.execute("COMMIT")
                    return json.loads(existing["result_json"])

                eligible = {
                    row["quote_id"]: row
                    for row in quote_ledger.list_quotes(
                        eligible_only=True, as_of_utc=request.requested_at_utc
                    )
                }
                quote = eligible.get(request.quote_id)
                reason = None
                accepted_odds = None
                if quote is None:
                    reason = "quote_not_authoritatively_approved"
                else:
                    retrieved = datetime.fromisoformat(quote["retrieved_at_utc"].replace("Z", "+00:00"))
                    kickoff = datetime.fromisoformat(quote["kickoff_utc"].replace("Z", "+00:00"))
                    actual_odds = Decimal(str(quote["decimal_odds"]))
                    if request.requested_at_utc - retrieved > request.max_quote_age:
                        reason = "quote_stale"
                    elif request.requested_at_utc >= kickoff:
                        reason = "fixture_already_started"
                    elif abs(actual_odds / request.expected_decimal_odds - Decimal("1")) > request.max_price_drift_fraction:
                        reason = "price_moved_beyond_tolerance"
                    elif request.requested_stake > balance:
                        reason = "insufficient_paper_balance"
                    else:
                        accepted_odds = str(actual_odds)

                order_id = "paper-" + hashlib.sha256(request.idempotency_key.encode("utf-8")).hexdigest()[:24]
                status = "accepted" if reason is None else "rejected"
                result = {
                    "order_id": order_id, "idempotency_key": request.idempotency_key,
                    "portfolio_id": request.portfolio_id, "quote_id": request.quote_id,
                    "status": status, "reason": reason,
                    "requested_stake": str(request.requested_stake),
                    "accepted_stake": str(request.requested_stake) if status == "accepted" else "0",
                    "accepted_decimal_odds": accepted_odds,
                    "paper_only": True, "live_execution": False,
                }
                result["result_fingerprint"] = "sha256:" + hashlib.sha256(
                    json.dumps(result, sort_keys=True, separators=(",", ":")).encode("utf-8")
                ).hexdigest()
                now = _iso(request.requested_at_utc)
                self._connection.execute(
                    "INSERT INTO paper_orders VALUES (?, ?, ?, ?, ?, ?)",
                    (order_id, request.idempotency_key, request.portfolio_id,
                     request_json, json.dumps(result, sort_keys=True, separators=(",", ":")), now),
                )
                event = {"event_id": order_id + ":submitted", "order_id": order_id,
                         "status": status, "occurred_at_utc": now, "reason": reason}
                self._connection.execute(
                    "INSERT INTO paper_order_events VALUES (?, ?, ?, ?, ?)",
                    (event["event_id"], order_id, status, now,
                     json.dumps(event, sort_keys=True, separators=(",", ":"))),
                )
                self._connection.execute("COMMIT")
                return result
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def record_event(
        self, order_id: str, event_id: str, status: str, occurred_at_utc: datetime,
        *, reason: str | None = None,
    ) -> dict[str, Any]:
        """Append a valid paper-order lifecycle transition."""
        if not all(isinstance(v, str) and v.strip() for v in (order_id, event_id)):
            raise ValueError("order_id and event_id must be non-empty strings")
        allowed = {"partially_accepted", "cancelled", "settled", "void"}
        if status not in allowed:
            raise ValueError("unsupported paper order lifecycle status")
        occurred = _iso(_utc(occurred_at_utc, "occurred_at_utc"))
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                prior = self._connection.execute(
                    "SELECT event_json FROM paper_order_events WHERE event_id = ?", (event_id,)
                ).fetchone()
                event = {"event_id": event_id, "order_id": order_id, "status": status,
                         "occurred_at_utc": occurred, "reason": reason}
                encoded = json.dumps(event, sort_keys=True, separators=(",", ":"))
                if prior is not None:
                    if prior["event_json"] != encoded:
                        raise ValueError("event_id collision with different lifecycle evidence")
                    self._connection.execute("COMMIT")
                    return event
                rows = self._connection.execute(
                    """SELECT status, occurred_at_utc FROM paper_order_events
                    WHERE order_id = ? ORDER BY occurred_at_utc DESC, event_id DESC""",
                    (order_id,),
                ).fetchall()
                if not rows:
                    raise KeyError(f"unknown paper order: {order_id}")
                current_status = rows[0]["status"]
                current_time = rows[0]["occurred_at_utc"]
                if status not in ({"partially_accepted", "cancelled", "settled", "void"}
                                  if current_status == "accepted" else
                                  {"cancelled", "settled", "void"} if current_status == "partially_accepted" else set()):
                    raise ValueError(f"invalid lifecycle transition from {current_status} to {status}")
                if occurred < current_time:
                    raise ValueError("lifecycle event cannot precede the latest order event")
                self._connection.execute(
                    "INSERT INTO paper_order_events VALUES (?, ?, ?, ?, ?)",
                    (event_id, order_id, status, occurred, encoded),
                )
                self._connection.execute("COMMIT")
                return event
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def events(self, order_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                """SELECT event_json FROM paper_order_events
                WHERE order_id = ? ORDER BY occurred_at_utc, event_id""", (order_id,)
            ).fetchall()
        return [json.loads(row["event_json"]) for row in rows]
