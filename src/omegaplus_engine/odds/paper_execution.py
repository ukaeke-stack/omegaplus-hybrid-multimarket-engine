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
from omegaplus_engine.markets.catalog import get_market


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


def _balance(value: Decimal | str | int | float, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be finite and non-negative")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field} must be finite and non-negative") from None
    if not result.is_finite() or result < 0:
        raise ValueError(f"{field} must be finite and non-negative")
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
        expected_odds = _decimal(self.expected_decimal_odds, "expected_decimal_odds")
        if expected_odds <= 1:
            raise ValueError("expected_decimal_odds must be greater than 1")
        object.__setattr__(self, "expected_decimal_odds", expected_odds)
        object.__setattr__(self, "requested_at_utc", _utc(self.requested_at_utc, "requested_at_utc"))
        if not isinstance(self.max_quote_age, timedelta) or self.max_quote_age.total_seconds() <= 0:
            raise ValueError("max_quote_age must be a positive timedelta")
        drift = _balance(self.max_price_drift_fraction, "max_price_drift_fraction")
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
CREATE TABLE IF NOT EXISTS paper_order_settlements (
 settlement_id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES paper_orders(order_id),
 settlement_status TEXT NOT NULL CHECK(settlement_status IN ('won','lost','void')),
 observed_outcome TEXT, source_reference TEXT NOT NULL, scoreline TEXT,
 settled_at_utc TEXT NOT NULL, correction_of TEXT, reason TEXT, record_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_paper_settlements_order
 ON paper_order_settlements(order_id, settled_at_utc, settlement_id);
CREATE TRIGGER IF NOT EXISTS paper_settlements_no_update BEFORE UPDATE ON paper_order_settlements
 BEGIN SELECT RAISE(ABORT, 'paper settlements are append-only'); END;
CREATE TRIGGER IF NOT EXISTS paper_settlements_no_delete BEFORE DELETE ON paper_order_settlements
 BEGIN SELECT RAISE(ABORT, 'paper settlements are append-only'); END;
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
        balance = _balance(available_balance, "available_balance")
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

                reserved = self._reserved_balance(request.portfolio_id)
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
                    elif request.requested_stake > balance - reserved:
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
                    "match_id": quote["match_id"] if quote is not None else None,
                    "market_id": quote["market_id"] if quote is not None else None,
                    "selection": quote["selection"] if quote is not None else None,
                    "kickoff_utc": quote["kickoff_utc"] if quote is not None else None,
                    "available_balance_before": str(balance),
                    "reserved_balance_before": str(reserved),
                    "available_balance_after": str(balance - reserved - (request.requested_stake if status == "accepted" else Decimal("0"))),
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

    def _reserved_balance(self, portfolio_id: str) -> Decimal:
        rows = self._connection.execute(
            "SELECT order_id, result_json FROM paper_orders WHERE portfolio_id = ?",
            (portfolio_id,),
        ).fetchall()
        reserved = Decimal("0")
        for row in rows:
            result = json.loads(row["result_json"])
            events = self._connection.execute(
                """SELECT event_json FROM paper_order_events WHERE order_id = ?
                ORDER BY occurred_at_utc DESC, event_id DESC LIMIT 1""",
                (row["order_id"],),
            ).fetchone()
            if events is None:
                continue
            latest = json.loads(events["event_json"])
            if latest["status"] == "accepted":
                reserved += Decimal(result["accepted_stake"])
            elif latest["status"] == "partially_accepted":
                reserved += Decimal(latest["accepted_stake"])
        return reserved

    def record_event(
        self, order_id: str, event_id: str, status: str, occurred_at_utc: datetime,
        *, reason: str | None = None,
        accepted_stake: Decimal | str | int | float | None = None,
    ) -> dict[str, Any]:
        """Append a valid paper-order lifecycle transition."""
        if not all(isinstance(v, str) and v.strip() for v in (order_id, event_id)):
            raise ValueError("order_id and event_id must be non-empty strings")
        allowed = {"partially_accepted", "cancelled"}
        if status not in allowed:
            raise ValueError("unsupported paper order lifecycle status")
        occurred = _iso(_utc(occurred_at_utc, "occurred_at_utc"))
        partial_amount = _decimal(accepted_stake, "accepted_stake") if accepted_stake is not None else None
        if status == "partially_accepted" and partial_amount is None:
            raise ValueError("partially_accepted events require accepted_stake")
        if status != "partially_accepted" and partial_amount is not None:
            raise ValueError("accepted_stake is only valid for partially_accepted events")
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                prior = self._connection.execute(
                    "SELECT event_json FROM paper_order_events WHERE event_id = ?", (event_id,)
                ).fetchone()
                order_row = self._connection.execute(
                    "SELECT result_json FROM paper_orders WHERE order_id = ?", (order_id,)
                ).fetchone()
                if order_row is None:
                    raise KeyError(f"unknown paper order: {order_id}")
                order_result = json.loads(order_row["result_json"])
                if partial_amount is not None and partial_amount >= Decimal(order_result["requested_stake"]):
                    raise ValueError("partial accepted_stake must be less than requested_stake")
                event = {"event_id": event_id, "order_id": order_id, "status": status,
                         "occurred_at_utc": occurred, "reason": reason,
                         "accepted_stake": str(partial_amount) if partial_amount is not None else None}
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
                if status not in ({"partially_accepted", "cancelled"}
                                  if current_status == "accepted" else
                                  {"cancelled"} if current_status == "partially_accepted" else set()):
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

    def record_settlement(
        self,
        order_id: str,
        settlement_id: str,
        settlement_status: str,
        observed_outcome: str | None,
        source_reference: str,
        settled_at_utc: datetime,
        *,
        scoreline: str | None = None,
        correction_of: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Append a provenance-referenced paper settlement or explicit correction.

        The source reference is recorded, not authenticated by this ledger.
        """
        if not all(isinstance(value, str) and value.strip()
                   for value in (order_id, settlement_id, source_reference)):
            raise ValueError("order_id, settlement_id and source_reference must be non-empty")
        if settlement_status not in {"won", "lost", "void"}:
            raise ValueError("settlement_status must be won, lost or void")
        if settlement_status == "void":
            if observed_outcome is not None:
                raise ValueError("void settlement must not declare an observed outcome")
        elif not isinstance(observed_outcome, str) or not observed_outcome.strip():
            raise ValueError("settled outcomes require observed_outcome")
        settled = _iso(_utc(settled_at_utc, "settled_at_utc"))
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                order_row = self._connection.execute(
                    "SELECT result_json FROM paper_orders WHERE order_id = ?", (order_id,)
                ).fetchone()
                if order_row is None:
                    raise KeyError(f"unknown paper order: {order_id}")
                order = json.loads(order_row["result_json"])
                prior = self._connection.execute(
                    "SELECT record_json FROM paper_order_settlements WHERE settlement_id = ?",
                    (settlement_id,),
                ).fetchone()
                if prior is not None:
                    prior_record = json.loads(prior["record_json"])
                    retry_record = {
                        "settlement_id": settlement_id, "order_id": order_id,
                        "settlement_status": settlement_status, "observed_outcome": observed_outcome,
                        "source_reference": source_reference, "scoreline": scoreline,
                        "accepted_stake": prior_record["accepted_stake"],
                        "settled_at_utc": settled, "correction_of": correction_of, "reason": reason,
                    }
                    if prior_record != retry_record:
                        raise ValueError("settlement_id collision with different settlement evidence")
                    self._connection.execute("COMMIT")
                    return retry_record
                latest = self._connection.execute(
                    """SELECT settlement_id, settled_at_utc, record_json
                    FROM paper_order_settlements
                    WHERE order_id = ? ORDER BY settled_at_utc DESC, settlement_id DESC LIMIT 1""",
                    (order_id,),
                ).fetchone()
                if latest is None:
                    if correction_of is not None:
                        raise ValueError("initial settlement cannot reference a correction")
                    current = self._connection.execute(
                        """SELECT status, occurred_at_utc, event_json FROM paper_order_events
                        WHERE order_id = ? ORDER BY occurred_at_utc DESC, event_id DESC LIMIT 1""",
                        (order_id,),
                    ).fetchone()
                    if current is None or current["status"] not in {"accepted", "partially_accepted"}:
                        raise ValueError("only open accepted paper orders can receive initial settlement")
                    if settled < current["occurred_at_utc"]:
                        raise ValueError("settlement cannot precede the latest order event")
                    current_event = json.loads(current["event_json"])
                    accepted_stake = (
                        current_event["accepted_stake"]
                        if current["status"] == "partially_accepted"
                        else order["accepted_stake"]
                    )
                else:
                    if correction_of != latest["settlement_id"]:
                        raise ValueError("correction must reference the latest settlement ID")
                    if settled < latest["settled_at_utc"]:
                        raise ValueError("correction cannot precede the settlement it corrects")
                    accepted_stake = json.loads(latest["record_json"])["accepted_stake"]
                record = {
                    "settlement_id": settlement_id, "order_id": order_id,
                    "settlement_status": settlement_status, "observed_outcome": observed_outcome,
                    "source_reference": source_reference, "scoreline": scoreline,
                    "accepted_stake": accepted_stake,
                    "settled_at_utc": settled, "correction_of": correction_of, "reason": reason,
                }
                encoded = json.dumps(record, sort_keys=True, separators=(",", ":"))
                kickoff = datetime.fromisoformat(order["kickoff_utc"].replace("Z", "+00:00"))
                settled_dt = datetime.fromisoformat(settled.replace("Z", "+00:00"))
                if settled_dt < kickoff:
                    raise ValueError("settlement cannot precede fixture kickoff")
                if settlement_status != "void":
                    market = get_market(order["market_id"])
                    if order["selection"] not in market.outcomes or observed_outcome not in market.outcomes:
                        raise ValueError("settlement outcome must match the registered market outcome contract")
                    if settlement_status == "won" and observed_outcome != order["selection"]:
                        raise ValueError("won settlement outcome does not match selected outcome")
                    if settlement_status == "lost" and observed_outcome == order["selection"]:
                        raise ValueError("lost settlement outcome matches selected outcome")
                latest = self._connection.execute(
                    """SELECT settlement_id, settled_at_utc FROM paper_order_settlements
                    WHERE order_id = ? ORDER BY settled_at_utc DESC, settlement_id DESC LIMIT 1""",
                    (order_id,),
                ).fetchone()
                if latest is None:
                    if correction_of is not None:
                        raise ValueError("initial settlement cannot reference a correction")
                    current = self._connection.execute(
                        """SELECT status, occurred_at_utc FROM paper_order_events
                        WHERE order_id = ? ORDER BY occurred_at_utc DESC, event_id DESC LIMIT 1""",
                        (order_id,),
                    ).fetchone()
                    if current is None or current["status"] not in {"accepted", "partially_accepted"}:
                        raise ValueError("only open accepted paper orders can receive initial settlement")
                    if settled < current["occurred_at_utc"]:
                        raise ValueError("settlement cannot precede the latest order event")
                else:
                    if correction_of != latest["settlement_id"]:
                        raise ValueError("correction must reference the latest settlement ID")
                    if settled < latest["settled_at_utc"]:
                        raise ValueError("correction cannot precede the settlement it corrects")
                self._connection.execute(
                    "INSERT INTO paper_order_settlements VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (settlement_id, order_id, settlement_status, observed_outcome,
                     source_reference, scoreline, settled, correction_of, reason, encoded),
                )
                event_status = "void" if settlement_status == "void" else "settled"
                event = {
                    "event_id": settlement_id, "order_id": order_id, "status": event_status,
                    "occurred_at_utc": settled, "reason": reason,
                    "settlement_id": settlement_id,
                }
                self._connection.execute(
                    "INSERT INTO paper_order_events VALUES (?, ?, ?, ?, ?)",
                    (settlement_id, order_id, event_status, settled,
                     json.dumps(event, sort_keys=True, separators=(",", ":"))),
                )
                self._connection.execute("COMMIT")
                return record
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def settlements(self, order_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                """SELECT record_json FROM paper_order_settlements
                WHERE order_id = ? ORDER BY settled_at_utc, settlement_id""",
                (order_id,),
            ).fetchall()
        return [json.loads(row["record_json"]) for row in rows]

    def get_order(self, order_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._connection.execute(
                "SELECT result_json FROM paper_orders WHERE order_id = ?", (order_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"unknown paper order: {order_id}")
            result = json.loads(row["result_json"])
            latest = self._connection.execute(
                """SELECT event_json FROM paper_order_events WHERE order_id = ?
                ORDER BY occurred_at_utc DESC, event_id DESC LIMIT 1""",
                (order_id,),
            ).fetchone()
        latest_event = json.loads(latest["event_json"])
        result["current_status"] = latest_event["status"]
        if latest_event["status"] == "partially_accepted":
            result["accepted_stake"] = latest_event["accepted_stake"]
        return result

    def events(self, order_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                """SELECT event_json FROM paper_order_events
                WHERE order_id = ? ORDER BY occurred_at_utc, event_id""", (order_id,)
            ).fetchall()
        return [json.loads(row["event_json"]) for row in rows]
