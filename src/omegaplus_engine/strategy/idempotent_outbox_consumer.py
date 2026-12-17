"""Transactional inbox guard for idempotent outbox side effects.

The inbox receipt and the consumer's local database effects are committed in
one SQLite transaction. This cannot make arbitrary external HTTP/API effects
exactly-once; external systems must provide their own idempotency key or
transactional integration.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Callable

from omegaplus_engine.strategy.transactional_outbox import OutboxEvent


class SQLiteIdempotentConsumer:
    """Deduplicate (account_id, event_id) while atomically applying local effects."""

    def __init__(self, database: str) -> None:
        if not isinstance(database, str) or not database.strip():
            raise ValueError("database must be a non-empty path")
        if database != ":memory:":
            Path(database).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(database, timeout=5.0)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA busy_timeout = 5000")
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS consumed_outbox_events (
                account_id TEXT NOT NULL,
                event_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                consumed_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (account_id, event_id)
            )
        """)
        self._db.commit()

    @staticmethod
    def _digest(event: OutboxEvent) -> str:
        canonical = json.dumps(
            {"event_type": event.event_type, "payload": event.payload},
            sort_keys=True, separators=(",", ":"), allow_nan=False,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def process(
        self,
        event: OutboxEvent,
        apply_effect: Callable[[sqlite3.Connection, OutboxEvent], None],
    ) -> dict[str, str]:
        if not isinstance(event, OutboxEvent):
            raise ValueError("event must be an OutboxEvent")
        if not callable(apply_effect):
            raise ValueError("apply_effect must be callable")
        digest = self._digest(event)
        self._db.execute("BEGIN IMMEDIATE")
        try:
            existing = self._db.execute(
                "SELECT payload_sha256 FROM consumed_outbox_events "
                "WHERE account_id=? AND event_id=?",
                (event.account_id, event.event_id),
            ).fetchone()
            if existing:
                if existing["payload_sha256"] != digest:
                    raise ValueError("event identifier reused with conflicting content")
                self._db.commit()
                return {"status": "duplicate_ignored", "event_id": event.event_id}

            self._db.execute(
                "INSERT INTO consumed_outbox_events(account_id,event_id,event_type,payload_sha256) "
                "VALUES(?,?,?,?)",
                (event.account_id, event.event_id, event.event_type, digest),
            )
            apply_effect(self._db, event)
            self._db.commit()
            return {"status": "processed", "event_id": event.event_id}
        except Exception:
            self._db.rollback()
            raise

    def close(self) -> None:
        self._db.close()
