"""Append-only links between forecasts and verified integrity evidence.

Trace records reference existing audit events. They never mutate forecast
records, predictions, provider permissions, or model promotion state.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import sqlite3
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ForecastAuditTrace:
    trace_id: str
    forecast_id: str
    audit_event_id: str
    recorded_at_utc: datetime
    evidence_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ("trace_id", "forecast_id", "audit_event_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        if not isinstance(self.recorded_at_utc, datetime) or self.recorded_at_utc.tzinfo is None or self.recorded_at_utc.utcoffset() is None:
            raise ValueError("recorded_at_utc must be timezone-aware")
        if not isinstance(self.evidence_refs, tuple):
            raise TypeError("evidence_refs must be a tuple")
        if any(not isinstance(item, str) or not item.strip() for item in self.evidence_refs):
            raise ValueError("evidence_refs must contain non-empty strings")
        if len(self.evidence_refs) != len(set(self.evidence_refs)):
            raise ValueError("evidence_refs cannot contain duplicates")

    def payload(self) -> dict:
        return {
            "trace_id": self.trace_id,
            "forecast_id": self.forecast_id,
            "audit_event_id": self.audit_event_id,
            "recorded_at_utc": self.recorded_at_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "evidence_refs": list(self.evidence_refs),
        }


@dataclass(frozen=True, slots=True)
class ForecastAuditTraceEntry:
    sequence: int
    trace: ForecastAuditTrace
    previous_hash: str
    trace_hash: str


class SQLiteForecastAuditTraceStore:
    """Persist forecast-to-evidence references in a separately verified chain."""

    def __init__(self, database_path: str | Path, *, timeout_seconds: float = 5.0) -> None:
        if not isinstance(timeout_seconds, (int, float)) or isinstance(timeout_seconds, bool) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.database_path = str(database_path)
        if not self.database_path:
            raise ValueError("database_path must be non-empty")
        self.timeout_seconds = float(timeout_seconds)
        with self._connect() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS forecast_audit_traces (
                    sequence INTEGER PRIMARY KEY CHECK(sequence > 0),
                    trace_id TEXT NOT NULL UNIQUE,
                    forecast_id TEXT NOT NULL,
                    audit_event_id TEXT NOT NULL,
                    trace_json TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    trace_hash TEXT NOT NULL UNIQUE,
                    FOREIGN KEY(audit_event_id) REFERENCES integrity_audit_entries(event_id)
                )
            """)
            connection.execute("""
                CREATE TRIGGER IF NOT EXISTS forecast_audit_traces_no_update
                BEFORE UPDATE ON forecast_audit_traces
                BEGIN SELECT RAISE(ABORT, 'forecast audit traces are append-only'); END
            """)
            connection.execute("""
                CREATE TRIGGER IF NOT EXISTS forecast_audit_traces_no_delete
                BEFORE DELETE ON forecast_audit_traces
                BEGIN SELECT RAISE(ABORT, 'forecast audit traces are append-only'); END
            """)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=self.timeout_seconds, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _hash(sequence: int, payload: dict, previous_hash: str) -> str:
        body = {"sequence": sequence, "trace": payload, "previous_hash": previous_hash}
        encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        return "sha256:" + hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _from_json(value: str) -> ForecastAuditTrace:
        data = json.loads(value)
        timestamp = data["recorded_at_utc"]
        if timestamp.endswith("Z"):
            timestamp = timestamp[:-1] + "+00:00"
        data["recorded_at_utc"] = datetime.fromisoformat(timestamp)
        data["evidence_refs"] = tuple(data["evidence_refs"])
        return ForecastAuditTrace(**data)

    def load(self) -> tuple[ForecastAuditTraceEntry, ...]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT sequence, trace_json, previous_hash, trace_hash "
                "FROM forecast_audit_traces ORDER BY sequence"
            ).fetchall()
        entries = tuple(
            ForecastAuditTraceEntry(row["sequence"], self._from_json(row["trace_json"]),
                                    row["previous_hash"], row["trace_hash"])
            for row in rows
        )
        previous_hash = "genesis"
        seen: set[str] = set()
        for sequence, entry in enumerate(entries, start=1):
            if entry.sequence != sequence or entry.previous_hash != previous_hash:
                raise ValueError("forecast audit trace sequence or chain link is invalid")
            if entry.trace.trace_id in seen:
                raise ValueError("duplicate forecast audit trace ID")
            expected = self._hash(sequence, entry.trace.payload(), previous_hash)
            if entry.trace_hash != expected:
                raise ValueError("forecast audit trace hash verification failed")
            seen.add(entry.trace.trace_id)
            previous_hash = entry.trace_hash
        return entries

    def append(self, trace: ForecastAuditTrace) -> tuple[ForecastAuditTraceEntry, ...]:
        if not isinstance(trace, ForecastAuditTrace):
            raise TypeError("trace must be ForecastAuditTrace")
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            audit_exists = connection.execute(
                "SELECT 1 FROM integrity_audit_entries WHERE event_id = ?",
                (trace.audit_event_id,),
            ).fetchone()
            if audit_exists is None:
                raise ValueError("audit_event_id must reference an existing integrity audit event")
            rows = connection.execute(
                "SELECT sequence, trace_json, previous_hash, trace_hash "
                "FROM forecast_audit_traces ORDER BY sequence"
            ).fetchall()
            previous_hash = rows[-1]["trace_hash"] if rows else "genesis"
            sequence = len(rows) + 1
            if any(self._from_json(row["trace_json"]).trace_id == trace.trace_id for row in rows):
                raise ValueError("duplicate trace_id")
            entry_hash = self._hash(sequence, trace.payload(), previous_hash)
            trace_json = json.dumps(trace.payload(), sort_keys=True, separators=(",", ":"), allow_nan=False)
            connection.execute(
                "INSERT INTO forecast_audit_traces "
                "(sequence, trace_id, forecast_id, audit_event_id, trace_json, previous_hash, trace_hash) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (sequence, trace.trace_id, trace.forecast_id, trace.audit_event_id,
                 trace_json, previous_hash, entry_hash),
            )
            connection.execute("COMMIT")
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()
        return self.load()
