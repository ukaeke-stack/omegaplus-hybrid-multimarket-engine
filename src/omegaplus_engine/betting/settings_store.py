"""SQLite persistence for isolated user betting preferences and append-only audit.

Bookmaker credentials are intentionally not stored here; deployments must use a
secret manager or the bookmaker's delegated authorization flow.
"""
from __future__ import annotations

from contextlib import closing

import hashlib
import json
import sqlite3
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

from .controls import UserBettingSettings


class UserBettingSettingsStore:
    def __init__(self, database_path: str | Path) -> None:
        self.path = str(database_path)
        if self.path == ":memory:":
            raise ValueError("durable file-backed SQLite storage is required")
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS user_betting_settings (
                    user_id TEXT PRIMARY KEY,
                    settings_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS user_betting_audit (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TRIGGER IF NOT EXISTS user_betting_audit_no_update
                BEFORE UPDATE ON user_betting_audit BEGIN
                    SELECT RAISE(ABORT, 'append-only audit');
                END;
                CREATE TRIGGER IF NOT EXISTS user_betting_audit_no_delete
                BEFORE DELETE ON user_betting_audit BEGIN
                    SELECT RAISE(ABORT, 'append-only audit');
                END;
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        return db

    @staticmethod
    def _serialize(settings: UserBettingSettings) -> str:
        payload = asdict(settings)
        for key in ("maximum_stake", "daily_budget", "daily_loss_limit"):
            payload[key] = str(payload[key])
        for key in ("allowed_markets", "allowed_competitions"):
            payload[key] = sorted(payload[key])
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))

    def save(self, settings: UserBettingSettings) -> None:
        serialized = self._serialize(settings)
        digest = hashlib.sha256(serialized.encode()).hexdigest()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT event_hash FROM user_betting_audit ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            previous = row["event_hash"] if row else "0" * 64
            material = f"{settings.user_id}|settings_updated|{digest}|{previous}"
            event_hash = hashlib.sha256(material.encode()).hexdigest()
            db.execute(
                """INSERT INTO user_betting_settings(user_id, settings_json, updated_at)
                   VALUES(?,?,CURRENT_TIMESTAMP)
                   ON CONFLICT(user_id) DO UPDATE SET
                   settings_json=excluded.settings_json, updated_at=CURRENT_TIMESTAMP""",
                (settings.user_id, serialized),
            )
            db.execute(
                """INSERT INTO user_betting_audit
                   (user_id,event_type,payload_sha256,previous_hash,event_hash)
                   VALUES(?,?,?,?,?)""",
                (settings.user_id, "settings_updated", digest, previous, event_hash),
            )
            db.commit()

    def get(self, user_id: str) -> UserBettingSettings | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT settings_json FROM user_betting_settings WHERE user_id=?",
                (user_id,),
            ).fetchone()
        if row is None:
            return None
        payload = json.loads(row["settings_json"])
        payload["maximum_stake"] = Decimal(payload["maximum_stake"])
        payload["daily_budget"] = Decimal(payload["daily_budget"])
        payload["daily_loss_limit"] = Decimal(payload["daily_loss_limit"])
        payload["allowed_markets"] = frozenset(payload["allowed_markets"])
        payload["allowed_competitions"] = frozenset(payload["allowed_competitions"])
        return UserBettingSettings(**payload)

    def verify_audit_chain(self) -> bool:
        with closing(self._connect()) as db:
            rows = db.execute(
                """SELECT user_id,event_type,payload_sha256,previous_hash,event_hash
                   FROM user_betting_audit ORDER BY sequence"""
            ).fetchall()
        previous = "0" * 64
        for row in rows:
            if row["previous_hash"] != previous:
                return False
            material = (
                f"{row['user_id']}|{row['event_type']}|"
                f"{row['payload_sha256']}|{previous}"
            )
            expected = hashlib.sha256(material.encode()).hexdigest()
            if expected != row["event_hash"]:
                return False
            previous = expected
        return True
