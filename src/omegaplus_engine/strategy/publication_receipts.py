"""Durable, append-only publication intent and receipt ledger.

This is a persistence primitive, not a production serving adapter. It does not
authenticate actors, invoke publishers, or prove that an external delivery occurred.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading


def _utc(value: datetime | None, field: str) -> str:
    stamp = value or datetime.now(timezone.utc)
    if not isinstance(stamp, datetime) or stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return stamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _canonical_json(value: object) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("publication payload and event details must be finite JSON values") from exc


def _sha(value: str) -> str:
    return "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()


class IdempotencyConflict(ValueError):
    """An idempotency key was reused for a different request or event."""


class PublicationReceiptStore:
    """Persist immutable publication intents and append-only delivery/audit events.

    Call prepare() before attempting external delivery. After delivery, append a
    submitted or failed event. A timeout after external delivery remains ambiguous:
    the caller must reconcile with the external publisher before retrying.
    """

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._connection = sqlite3.connect(
            str(database), check_same_thread=False, isolation_level=None,
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.RLock()
        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS publication_intents (
                receipt_id TEXT PRIMARY KEY,
                idempotency_key TEXT NOT NULL UNIQUE,
                payload_json TEXT NOT NULL,
                payload_fingerprint TEXT NOT NULL,
                actor TEXT NOT NULL,
                created_at_utc TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS publication_events (
                event_id TEXT PRIMARY KEY,
                receipt_id TEXT NOT NULL REFERENCES publication_intents(receipt_id),
                event_type TEXT NOT NULL CHECK(event_type IN ('prepared','submitted','failed')),
                actor TEXT NOT NULL,
                occurred_at_utc TEXT NOT NULL,
                details_json TEXT NOT NULL,
                event_fingerprint TEXT NOT NULL,
                UNIQUE(receipt_id, event_type)
            );
            CREATE INDEX IF NOT EXISTS idx_publication_events_receipt_time
                ON publication_events(receipt_id, occurred_at_utc, event_id);
            CREATE TRIGGER IF NOT EXISTS publication_intents_no_update
                BEFORE UPDATE ON publication_intents
                BEGIN SELECT RAISE(ABORT, 'publication intents are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS publication_intents_no_delete
                BEFORE DELETE ON publication_intents
                BEGIN SELECT RAISE(ABORT, 'publication intents are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS publication_events_no_update
                BEFORE UPDATE ON publication_events
                BEGIN SELECT RAISE(ABORT, 'publication events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS publication_events_no_delete
                BEFORE DELETE ON publication_events
                BEGIN SELECT RAISE(ABORT, 'publication events are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    @staticmethod
    def _actor(actor: str) -> str:
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("actor must be non-empty")
        return actor.strip()

    @staticmethod
    def _key(key: str) -> str:
        if not isinstance(key, str) or not key.strip():
            raise ValueError("idempotency_key must be non-empty")
        return key.strip()

    def prepare(
        self,
        idempotency_key: str,
        payload: Mapping,
        *,
        actor: str,
        occurred_at_utc: datetime | None = None,
    ) -> dict:
        """Record a publication intent; identical retries return the same receipt."""
        key = self._key(idempotency_key)
        who = self._actor(actor)
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        encoded = _canonical_json(payload)
        fingerprint = _sha(encoded)
        occurred = _utc(occurred_at_utc, "occurred_at_utc")
        receipt_id = _sha("omegaplus-publication:" + key)
        details = _canonical_json({"payload_fingerprint": fingerprint})
        event_fingerprint = _sha(_canonical_json({
            "receipt_id": receipt_id, "event_type": "prepared", "actor": who,
            "occurred_at_utc": occurred, "details_json": details,
        }))
        event_id = _sha(receipt_id + ":prepared")

        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                existing = self._connection.execute(
                    "SELECT receipt_id, payload_fingerprint FROM publication_intents WHERE idempotency_key = ?",
                    (key,),
                ).fetchone()
                if existing is not None:
                    if existing["payload_fingerprint"] != fingerprint:
                        raise IdempotencyConflict("idempotency key already belongs to a different payload")
                    self._connection.execute("COMMIT")
                    return self.get_receipt(existing["receipt_id"])

                self._connection.execute(
                    "INSERT INTO publication_intents VALUES (?, ?, ?, ?, ?, ?)",
                    (receipt_id, key, encoded, fingerprint, who, occurred),
                )
                self._connection.execute(
                    "INSERT INTO publication_events VALUES (?, ?, 'prepared', ?, ?, ?, ?)",
                    (event_id, receipt_id, who, occurred, details, event_fingerprint),
                )
                self._connection.execute("COMMIT")
            except Exception:
                if self._connection.in_transaction:
                    self._connection.execute("ROLLBACK")
                raise
        return self.get_receipt(receipt_id)

    def record_delivery_event(
        self,
        receipt_id: str,
        event_type: str,
        *,
        actor: str,
        details: Mapping | None = None,
        occurred_at_utc: datetime | None = None,
    ) -> dict:
        """Append one terminal delivery event; identical retries are idempotent."""
        if event_type not in {"submitted", "failed"}:
            raise ValueError("event_type must be 'submitted' or 'failed'")
        if not isinstance(receipt_id, str) or not receipt_id.strip():
            raise ValueError("receipt_id must be non-empty")
        who = self._actor(actor)
        event_details = details if details is not None else {}
        if not isinstance(event_details, Mapping):
            raise ValueError("details must be a mapping")
        encoded_details = _canonical_json(event_details)
        occurred = _utc(occurred_at_utc, "occurred_at_utc")
        event_id = _sha(receipt_id + ":" + event_type)
        fingerprint = _sha(_canonical_json({
            "receipt_id": receipt_id, "event_type": event_type, "actor": who,
            "occurred_at_utc": occurred, "details_json": encoded_details,
        }))

        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                intent = self._connection.execute(
                    "SELECT created_at_utc FROM publication_intents WHERE receipt_id = ?", (receipt_id,)
                ).fetchone()
                if intent is None:
                    raise KeyError(f"unknown publication receipt: {receipt_id}")
                if occurred < intent["created_at_utc"]:
                    raise ValueError("delivery event cannot precede publication intent")
                existing = self._connection.execute(
                    "SELECT event_fingerprint FROM publication_events WHERE receipt_id = ? AND event_type = ?",
                    (receipt_id, event_type),
                ).fetchone()
                if existing is not None:
                    if existing["event_fingerprint"] != fingerprint:
                        raise IdempotencyConflict("delivery event already exists with different content")
                    self._connection.execute("COMMIT")
                    return self.get_receipt(receipt_id)
                terminal = self._connection.execute(
                    "SELECT event_type FROM publication_events WHERE receipt_id = ? "
                    "AND event_type IN ('submitted','failed')", (receipt_id,),
                ).fetchone()
                if terminal is not None:
                    raise IdempotencyConflict("publication receipt already has a terminal delivery event")
                self._connection.execute(
                    "INSERT INTO publication_events VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (event_id, receipt_id, event_type, who, occurred, encoded_details, fingerprint),
                )
                self._connection.execute("COMMIT")
            except Exception:
                if self._connection.in_transaction:
                    self._connection.execute("ROLLBACK")
                raise
        return self.get_receipt(receipt_id)

    def get_by_idempotency_key(self, idempotency_key: str) -> dict:
        """Look up an immutable receipt using its stable correlation key."""
        key = self._key(idempotency_key)
        with self._lock:
            row = self._connection.execute(
                "SELECT receipt_id FROM publication_intents WHERE idempotency_key = ?",
                (key,),
            ).fetchone()
        if row is None:
            raise KeyError(f"unknown publication idempotency key: {key}")
        return self.get_receipt(row["receipt_id"])

    def get_receipt(self, receipt_id: str) -> dict:
        """Return an intent and its ordered immutable event history."""
        with self._lock:
            intent = self._connection.execute(
                "SELECT * FROM publication_intents WHERE receipt_id = ?", (receipt_id,)
            ).fetchone()
            if intent is None:
                raise KeyError(f"unknown publication receipt: {receipt_id}")
            events = self._connection.execute(
                "SELECT event_id, event_type, actor, occurred_at_utc, details_json, event_fingerprint "
                "FROM publication_events WHERE receipt_id = ? ORDER BY occurred_at_utc, CASE event_type WHEN 'prepared' THEN 0 ELSE 1 END, event_id",
                (receipt_id,),
            ).fetchall()
        history = [{
            "event_id": row["event_id"], "event_type": row["event_type"],
            "actor": row["actor"], "occurred_at_utc": row["occurred_at_utc"],
            "details": json.loads(row["details_json"]),
            "event_fingerprint": row["event_fingerprint"],
        } for row in events]
        latest = history[-1]["event_type"] if history else "unknown"
        return {
            "receipt_id": intent["receipt_id"],
            "idempotency_key": intent["idempotency_key"],
            "payload": json.loads(intent["payload_json"]),
            "payload_fingerprint": intent["payload_fingerprint"],
            "actor": intent["actor"],
            "created_at_utc": intent["created_at_utc"],
            "status": latest,
            "events": history,
        }
