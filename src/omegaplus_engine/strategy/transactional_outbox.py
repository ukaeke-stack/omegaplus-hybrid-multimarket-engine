"""Transactional SQLite outbox with leased delivery and bounded retries.

The payload and its delivery task are committed atomically. This component does
not call an external publisher or guarantee exactly-once external side effects.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import uuid


def _stamp(value: datetime | None) -> str:
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return current.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _json(value: object) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("outbox payload must be finite JSON data") from exc


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class OutboxConflict(ValueError):
    """The request conflicts with an existing idempotency or lease state."""


class TransactionalOutbox:
    """Persist forecast intent and queue entry in one transaction."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys=ON")
        self._lock = threading.RLock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS outbox_items (
                item_id TEXT PRIMARY KEY,
                idempotency_key TEXT NOT NULL UNIQUE,
                payload_json TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('pending','leased','delivered','dead_letter')),
                attempts INTEGER NOT NULL DEFAULT 0,
                available_at TEXT NOT NULL,
                lease_owner TEXT,
                lease_token TEXT,
                lease_until TEXT,
                last_error TEXT
            );
            CREATE INDEX IF NOT EXISTS outbox_ready_idx
                ON outbox_items(state, available_at, lease_until);
            CREATE TABLE IF NOT EXISTS outbox_events (
                event_id TEXT PRIMARY KEY,
                item_id TEXT NOT NULL REFERENCES outbox_items(item_id),
                event_type TEXT NOT NULL,
                worker TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                details_json TEXT NOT NULL,
                event_hash TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS outbox_events_item_idx
                ON outbox_events(item_id, occurred_at, event_id);
            CREATE TRIGGER IF NOT EXISTS outbox_events_no_update
                BEFORE UPDATE ON outbox_events
                BEGIN SELECT RAISE(ABORT, 'outbox events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS outbox_events_no_delete
                BEFORE DELETE ON outbox_events
                BEGIN SELECT RAISE(ABORT, 'outbox events are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @staticmethod
    def _event_id(item_id: str, event_type: str, occurred_at: str, details: str) -> str:
        return _digest("|".join((item_id, event_type, occurred_at, details)))

    def _event(self, item_id: str, event_type: str, worker: str, at: str, details: Mapping) -> None:
        encoded = _json(details)
        event_id = self._event_id(item_id, event_type, at, encoded)
        event_hash = _digest(event_id + encoded)
        self._db.execute(
            "INSERT INTO outbox_events VALUES (?, ?, ?, ?, ?, ?, ?)",
            (event_id, item_id, event_type, worker, at, encoded, event_hash),
        )

    def enqueue(self, idempotency_key: str, payload: Mapping, *, now: datetime | None = None) -> dict:
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise ValueError("idempotency_key must be non-empty")
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        key = idempotency_key.strip()
        encoded = _json(payload)
        payload_hash = _digest(encoded)
        at = _stamp(now)
        item_id = _digest("omegaplus-outbox:" + key)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                existing = self._db.execute(
                    "SELECT item_id,payload_hash FROM outbox_items WHERE idempotency_key=?", (key,)
                ).fetchone()
                if existing:
                    if existing["payload_hash"] != payload_hash:
                        raise OutboxConflict("idempotency key reused with different payload")
                    self._db.execute("COMMIT")
                    return self.get(item_id)
                self._db.execute(
                    "INSERT INTO outbox_items "
                    "(item_id,idempotency_key,payload_json,payload_hash,created_at,state,attempts,available_at) "
                    "VALUES (?,?,?,?,?,'pending',0,?)",
                    (item_id,key,encoded,payload_hash,at,at),
                )
                self._event(item_id, "queued", "system", at, {"payload_hash": payload_hash})
                self._db.execute("COMMIT")
            except Exception:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise
        return self.get(item_id)

    def claim(self, worker: str, *, lease_seconds: int = 60, now: datetime | None = None) -> dict | None:
        if not isinstance(worker, str) or not worker.strip():
            raise ValueError("worker must be non-empty")
        if not isinstance(lease_seconds, int) or isinstance(lease_seconds, bool) or lease_seconds < 1:
            raise ValueError("lease_seconds must be a positive integer")
        owner = worker.strip()
        at = _stamp(now)
        dt = datetime.fromisoformat(at.replace("Z", "+00:00"))
        until = _stamp(dt + timedelta(seconds=lease_seconds))
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT * FROM outbox_items WHERE "
                    "(state='pending' AND available_at<=?) OR "
                    "(state='leased' AND lease_until<=?) "
                    "ORDER BY available_at,created_at,item_id LIMIT 1",
                    (at,at),
                ).fetchone()
                if row is None:
                    self._db.execute("COMMIT")
                    return None
                if row["state"] == "leased":
                    self._event(row["item_id"], "lease_expired", owner, at,
                                {"previous_worker": row["lease_owner"]})
                token = uuid.uuid4().hex
                self._db.execute(
                    "UPDATE outbox_items SET state='leased',attempts=attempts+1,"
                    "lease_owner=?,lease_token=?,lease_until=?,last_error=NULL WHERE item_id=?",
                    (owner,token,until,row["item_id"]),
                )
                self._event(row["item_id"], "claimed", owner, at, {"lease_until": until})
                self._db.execute("COMMIT")
            except Exception:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise
        item = self.get(row["item_id"])
        return {
            "item_id": row["item_id"], "payload": item["payload"],
            "lease_owner": owner, "lease_token": token,
            "lease_until": until, "attempts": item["attempts"],
        }

    def acknowledge(self, item_id: str, lease_token: str, *, worker: str,
                    external_receipt: str, now: datetime | None = None) -> dict:
        if not isinstance(external_receipt, str) or not external_receipt.strip():
            raise ValueError("external_receipt must be non-empty")
        owner = worker.strip()
        at = _stamp(now)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT state,lease_owner,lease_token,lease_until FROM outbox_items WHERE item_id=?", (item_id,)
                ).fetchone()
                if row is None:
                    raise KeyError(item_id)
                if (row["state"] != "leased" or row["lease_owner"] != owner
                        or row["lease_token"] != lease_token or row["lease_until"] <= at):
                    raise OutboxConflict("lease token is stale, expired, or owned by another worker")
                self._db.execute(
                    "UPDATE outbox_items SET state='delivered',lease_owner=NULL,lease_token=NULL,"
                    "lease_until=NULL WHERE item_id=?", (item_id,)
                )
                self._event(item_id, "delivered", owner, at, {"external_receipt": external_receipt.strip()})
                self._db.execute("COMMIT")
            except Exception:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise
        return self.get(item_id)

    def retry_or_dead_letter(self, item_id: str, lease_token: str, *, worker: str,
                             error: str, retry_after_seconds: int = 30,
                             max_attempts: int = 5, now: datetime | None = None) -> dict:
        if not isinstance(error, str) or not error.strip():
            raise ValueError("error must be non-empty")
        if not isinstance(retry_after_seconds, int) or isinstance(retry_after_seconds, bool) or retry_after_seconds < 0:
            raise ValueError("retry_after_seconds must be non-negative")
        if not isinstance(max_attempts, int) or isinstance(max_attempts, bool) or max_attempts < 1:
            raise ValueError("max_attempts must be positive")
        owner = worker.strip()
        at = _stamp(now)
        dt = datetime.fromisoformat(at.replace("Z", "+00:00"))
        available = _stamp(dt + timedelta(seconds=retry_after_seconds))
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT state,lease_owner,lease_token,lease_until,attempts FROM outbox_items WHERE item_id=?",
                    (item_id,),
                ).fetchone()
                if row is None:
                    raise KeyError(item_id)
                if (row["state"] != "leased" or row["lease_owner"] != owner
                        or row["lease_token"] != lease_token or row["lease_until"] <= at):
                    raise OutboxConflict("lease token is stale, expired, or owned by another worker")
                terminal = row["attempts"] >= max_attempts
                state = "dead_letter" if terminal else "pending"
                event = "dead_letter" if terminal else "retry_scheduled"
                self._db.execute(
                    "UPDATE outbox_items SET state=?,available_at=?,lease_owner=NULL,lease_token=NULL,"
                    "lease_until=NULL,last_error=? WHERE item_id=?",
                    (state,available,error.strip(),item_id),
                )
                self._event(item_id,event,owner,at,{"attempt":row["attempts"],"error":error.strip(),
                                                   "available_at":available})
                self._db.execute("COMMIT")
            except Exception:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise
        return self.get(item_id)

    def get_by_idempotency_key(self, idempotency_key: str) -> dict:
        """Look up an item by its stable caller-supplied correlation key."""
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise ValueError("idempotency_key must be non-empty")
        with self._lock:
            row = self._db.execute(
                "SELECT item_id FROM outbox_items WHERE idempotency_key=?",
                (idempotency_key.strip(),),
            ).fetchone()
        if row is None:
            raise KeyError(idempotency_key)
        return self.get(row["item_id"])

    def get(self, item_id: str) -> dict:
        with self._lock:
            row = self._db.execute("SELECT * FROM outbox_items WHERE item_id=?", (item_id,)).fetchone()
            if row is None:
                raise KeyError(item_id)
            events = self._db.execute(
                "SELECT event_type,worker,occurred_at,details_json FROM outbox_events "
                "WHERE item_id=? ORDER BY occurred_at,event_id", (item_id,)
            ).fetchall()
        return {
            "item_id": item_id, "payload": json.loads(row["payload_json"]),
            "payload_hash": row["payload_hash"], "state": row["state"],
            "attempts": row["attempts"], "available_at": row["available_at"],
            "lease_owner": row["lease_owner"], "lease_until": row["lease_until"],
            "last_error": row["last_error"],
            "events": [{"event_type":e["event_type"],"worker":e["worker"],
                        "occurred_at":e["occurred_at"],"details":json.loads(e["details_json"])}
                       for e in events],
        }
