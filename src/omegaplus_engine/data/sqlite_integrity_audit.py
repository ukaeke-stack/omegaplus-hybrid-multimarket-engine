"""SQLite-backed durable persistence for the integrity audit hash chain.

The store provides transactional append and verified reload. SQLite triggers
reject row updates/deletes; filesystem access and database backups remain
operational security responsibilities of the host application.
"""
from __future__ import annotations

from datetime import datetime
import json
import sqlite3
from pathlib import Path

from .integrity_audit import (
    AuditEntry,
    AuditEvent,
    AuditEventType,
    IntegrityAuditLedger,
    ReviewDisposition,
)


class SQLiteIntegrityAuditStore:
    """Persist audit events with serialized writers and fail-closed verification."""

    def __init__(self, database_path: str | Path, *, timeout_seconds: float = 5.0) -> None:
        if not isinstance(timeout_seconds, (int, float)) or isinstance(timeout_seconds, bool) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.database_path = str(database_path)
        if not self.database_path:
            raise ValueError("database_path must be non-empty")
        self.timeout_seconds = float(timeout_seconds)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=self.timeout_seconds, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS integrity_audit_entries (
                    sequence INTEGER PRIMARY KEY CHECK(sequence > 0),
                    event_id TEXT NOT NULL UNIQUE,
                    event_json TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    entry_hash TEXT NOT NULL UNIQUE
                )
            """)
            connection.execute("""
                CREATE TRIGGER IF NOT EXISTS integrity_audit_no_update
                BEFORE UPDATE ON integrity_audit_entries
                BEGIN SELECT RAISE(ABORT, 'audit entries are append-only'); END
            """)
            connection.execute("""
                CREATE TRIGGER IF NOT EXISTS integrity_audit_no_delete
                BEFORE DELETE ON integrity_audit_entries
                BEGIN SELECT RAISE(ABORT, 'audit entries are append-only'); END
            """)

    @staticmethod
    def _event_from_json(value: str) -> AuditEvent:
        data = json.loads(value)
        timestamp = data["occurred_at_utc"]
        if timestamp.endswith("Z"):
            timestamp = timestamp[:-1] + "+00:00"
        data["occurred_at_utc"] = datetime.fromisoformat(timestamp)
        for name in ("retrieval_ids", "incident_ids", "fixture_ids", "evidence_refs"):
            data[name] = tuple(data[name])
        data["event_type"] = AuditEventType(data["event_type"])
        data["disposition"] = ReviewDisposition(data["disposition"])
        return AuditEvent(**data)

    def _load_on(self, connection: sqlite3.Connection) -> IntegrityAuditLedger:
        rows = connection.execute(
            "SELECT sequence, event_json, previous_hash, entry_hash "
            "FROM integrity_audit_entries ORDER BY sequence"
        ).fetchall()
        entries = tuple(
            AuditEntry(
                sequence=row["sequence"],
                event=self._event_from_json(row["event_json"]),
                previous_hash=row["previous_hash"],
                entry_hash=row["entry_hash"],
            )
            for row in rows
        )
        return IntegrityAuditLedger(entries=entries)

    def load(self) -> IntegrityAuditLedger:
        """Load the complete chain; malformed or tampered rows raise ValueError."""
        with self._connect() as connection:
            return self._load_on(connection)

    def append(self, event: AuditEvent) -> IntegrityAuditLedger:
        """Atomically append one unique event and return the verified full ledger."""
        if not isinstance(event, AuditEvent):
            raise TypeError("event must be AuditEvent")
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            ledger = self._load_on(connection)
            updated = ledger.append(event)
            entry = updated.entries[-1]
            event_json = json.dumps(event.payload(), sort_keys=True, separators=(",", ":"), allow_nan=False)
            connection.execute(
                "INSERT INTO integrity_audit_entries "
                "(sequence, event_id, event_json, previous_hash, entry_hash) VALUES (?, ?, ?, ?, ?)",
                (entry.sequence, event.event_id, event_json, entry.previous_hash, entry.entry_hash),
            )
            connection.execute("COMMIT")
            return updated
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()
