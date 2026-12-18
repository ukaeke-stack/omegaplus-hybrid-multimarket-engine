"""Durable user-scoped wager idempotency ledger; no external execution is performed."""
from __future__ import annotations

from contextlib import closing

import hashlib
import json
import sqlite3
from pathlib import Path


_TRANSITIONS = {
    "reserved": {"submitted", "rejected"},
    "submitted": {"accepted", "rejected"},
    "accepted": {"settled", "rejected"},
    "rejected": set(),
    "settled": set(),
}


class WagerLedger:
    """Single-host SQLite ledger with atomic duplicate reservation and audit chain."""

    def __init__(self, database_path: str | Path) -> None:
        self.path = str(database_path)
        if self.path == ":memory:":
            raise ValueError("durable file-backed SQLite storage is required")
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS wager_ledger (
                    user_id TEXT NOT NULL,
                    wager_id TEXT NOT NULL,
                    state TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(user_id, wager_id)
                );
                CREATE TABLE IF NOT EXISTS wager_audit (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    wager_id TEXT NOT NULL,
                    state TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TRIGGER IF NOT EXISTS wager_audit_no_update
                BEFORE UPDATE ON wager_audit BEGIN
                    SELECT RAISE(ABORT, 'append-only audit');
                END;
                CREATE TRIGGER IF NOT EXISTS wager_audit_no_delete
                BEFORE DELETE ON wager_audit BEGIN
                    SELECT RAISE(ABORT, 'append-only audit');
                END;
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        return db

    @staticmethod
    def _append_audit(db: sqlite3.Connection, user_id: str, wager_id: str,
                      state: str, payload_json: str) -> None:
        digest = hashlib.sha256(payload_json.encode()).hexdigest()
        row = db.execute(
            "SELECT event_hash FROM wager_audit ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        previous = row["event_hash"] if row else "0" * 64
        material = f"{user_id}|{wager_id}|{state}|{digest}|{previous}"
        event_hash = hashlib.sha256(material.encode()).hexdigest()
        db.execute(
            """INSERT INTO wager_audit
               (user_id,wager_id,state,payload_sha256,previous_hash,event_hash)
               VALUES(?,?,?,?,?,?)""",
            (user_id, wager_id, state, digest, previous, event_hash),
        )

    def reserve(self, user_id: str, wager_id: str, payload: dict) -> bool:
        """Atomically reserve an identity once. Exact retries return False."""
        if not user_id.strip() or not wager_id.strip():
            raise ValueError("user_id and wager_id are required")
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute(
                """INSERT OR IGNORE INTO wager_ledger(user_id,wager_id,state,payload_json)
                   VALUES(?,?,'reserved',?)""",
                (user_id, wager_id, encoded),
            )
            if cursor.rowcount != 1:
                existing = db.execute(
                    "SELECT payload_json FROM wager_ledger WHERE user_id=? AND wager_id=?",
                    (user_id, wager_id),
                ).fetchone()
                db.rollback()
                if existing is not None and existing["payload_json"] != encoded:
                    raise ValueError("wager_id_payload_conflict")
                return False
            self._append_audit(db, user_id, wager_id, "reserved", encoded)
            db.commit()
            return True

    def transition(self, user_id: str, wager_id: str, new_state: str, details: dict | None = None) -> bool:
        if new_state not in _TRANSITIONS:
            raise ValueError("unsupported wager state")
        details = details or {}
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT state,payload_json FROM wager_ledger WHERE user_id=? AND wager_id=?",
                (user_id, wager_id),
            ).fetchone()
            if row is None or new_state not in _TRANSITIONS[row["state"]]:
                db.rollback()
                return False
            payload = json.loads(row["payload_json"])
            payload["latest_event"] = details
            encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
            db.execute(
                """UPDATE wager_ledger SET state=?,payload_json=?,updated_at=CURRENT_TIMESTAMP
                   WHERE user_id=? AND wager_id=?""",
                (new_state, encoded, user_id, wager_id),
            )
            self._append_audit(db, user_id, wager_id, new_state, encoded)
            db.commit()
            return True

    def get_state(self, user_id: str, wager_id: str) -> str | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT state FROM wager_ledger WHERE user_id=? AND wager_id=?",
                (user_id, wager_id),
            ).fetchone()
        return row["state"] if row else None

    def verify_audit_chain(self) -> bool:
        with closing(self._connect()) as db:
            rows = db.execute(
                """SELECT user_id,wager_id,state,payload_sha256,previous_hash,event_hash
                   FROM wager_audit ORDER BY sequence"""
            ).fetchall()
        previous = "0" * 64
        for row in rows:
            if row["previous_hash"] != previous:
                return False
            material = (
                f"{row['user_id']}|{row['wager_id']}|{row['state']}|"
                f"{row['payload_sha256']}|{previous}"
            )
            expected = hashlib.sha256(material.encode()).hexdigest()
            if expected != row["event_hash"]:
                return False
            previous = expected
        return True
