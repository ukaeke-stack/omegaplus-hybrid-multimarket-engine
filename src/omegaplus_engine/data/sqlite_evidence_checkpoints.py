"""Independent append-only checkpoints for validated forecast-evidence reports.

The registry should use a database file separate from the live audit/trace
stores. Hash chaining detects accidental or partial modification, but does not
provide authenticity against an operator who can rewrite the registry.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import sqlite3
from pathlib import Path

from .forecast_evidence_report_validation import validate_forecast_evidence_report


@dataclass(frozen=True, slots=True)
class EvidenceCheckpoint:
    sequence: int
    checkpoint_id: str
    report_sha256: str
    report_json: str
    recorded_at_utc: datetime
    previous_hash: str
    checkpoint_hash: str


class SQLiteEvidenceCheckpointRegistry:
    """Persist validated report checkpoints in an independent SQLite chain."""

    def __init__(self, database_path: str | Path, *, timeout_seconds: float = 5.0) -> None:
        if not isinstance(timeout_seconds, (int, float)) or isinstance(timeout_seconds, bool) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.database_path = str(database_path)
        if not self.database_path:
            raise ValueError("database_path must be non-empty")
        self.timeout_seconds = float(timeout_seconds)
        with self._connect() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS evidence_checkpoints (
                    sequence INTEGER PRIMARY KEY CHECK(sequence > 0),
                    checkpoint_id TEXT NOT NULL UNIQUE,
                    report_sha256 TEXT NOT NULL,
                    report_json TEXT NOT NULL,
                    recorded_at_utc TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    checkpoint_hash TEXT NOT NULL UNIQUE
                )
            """)
            connection.execute("""
                CREATE TRIGGER IF NOT EXISTS evidence_checkpoints_no_update
                BEFORE UPDATE ON evidence_checkpoints
                BEGIN SELECT RAISE(ABORT, 'evidence checkpoints are append-only'); END
            """)
            connection.execute("""
                CREATE TRIGGER IF NOT EXISTS evidence_checkpoints_no_delete
                BEFORE DELETE ON evidence_checkpoints
                BEGIN SELECT RAISE(ABORT, 'evidence checkpoints are append-only'); END
            """)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.database_path, timeout=self.timeout_seconds, isolation_level=None
        )
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def _hash(sequence: int, checkpoint_id: str, report_sha256: str,
              recorded_at_utc: str, previous_hash: str) -> str:
        payload = {
            "sequence": sequence,
            "checkpoint_id": checkpoint_id,
            "report_sha256": report_sha256,
            "recorded_at_utc": recorded_at_utc,
            "previous_hash": previous_hash,
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        return "sha256:" + hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _entry(row: sqlite3.Row) -> EvidenceCheckpoint:
        timestamp = row["recorded_at_utc"]
        if timestamp.endswith("Z"):
            timestamp = timestamp[:-1] + "+00:00"
        return EvidenceCheckpoint(
            sequence=row["sequence"],
            checkpoint_id=row["checkpoint_id"],
            report_sha256=row["report_sha256"],
            report_json=row["report_json"],
            recorded_at_utc=datetime.fromisoformat(timestamp),
            previous_hash=row["previous_hash"],
            checkpoint_hash=row["checkpoint_hash"],
        )

    def _load_on(self, connection: sqlite3.Connection) -> tuple[EvidenceCheckpoint, ...]:
        rows = connection.execute(
            "SELECT sequence, checkpoint_id, report_sha256, report_json, "
            "recorded_at_utc, previous_hash, checkpoint_hash "
            "FROM evidence_checkpoints ORDER BY sequence"
        ).fetchall()
        entries = tuple(self._entry(row) for row in rows)
        previous_hash = "genesis"
        seen: set[str] = set()
        for sequence, entry in enumerate(entries, start=1):
            if entry.sequence != sequence or entry.previous_hash != previous_hash:
                raise ValueError("evidence checkpoint sequence or chain link is invalid")
            if not entry.checkpoint_id.strip() or entry.checkpoint_id in seen:
                raise ValueError("evidence checkpoint ID is empty or duplicated")
            validation = validate_forecast_evidence_report(entry.report_json)
            if not validation.valid:
                raise ValueError("checkpoint contains an invalid evidence report")
            report = json.loads(entry.report_json)
            if report["report_sha256"] != entry.report_sha256:
                raise ValueError("checkpoint report digest reference does not match report")
            timestamp = entry.recorded_at_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
            expected = self._hash(sequence, entry.checkpoint_id, entry.report_sha256, timestamp, previous_hash)
            if entry.checkpoint_hash != expected:
                raise ValueError("evidence checkpoint hash verification failed")
            seen.add(entry.checkpoint_id)
            previous_hash = entry.checkpoint_hash
        return entries

    def load(self) -> tuple[EvidenceCheckpoint, ...]:
        """Load and verify the complete registry; malformed rows fail closed."""
        with self._connect() as connection:
            return self._load_on(connection)

    def append(
        self,
        checkpoint_id: str,
        report_json: str,
        *,
        recorded_at_utc: datetime | None = None,
    ) -> EvidenceCheckpoint:
        """Append a validated report; identical ID/digest retries are idempotent."""
        if not isinstance(checkpoint_id, str) or not checkpoint_id.strip():
            raise ValueError("checkpoint_id must be non-empty")
        validation = validate_forecast_evidence_report(report_json)
        if not validation.valid:
            raise ValueError("report_json must be a valid forecast-evidence report: " + "; ".join(validation.errors))
        report = json.loads(report_json)
        report_digest = report["report_sha256"]
        if recorded_at_utc is None:
            recorded_at_utc = datetime.now(timezone.utc)
        if not isinstance(recorded_at_utc, datetime) or recorded_at_utc.tzinfo is None or recorded_at_utc.utcoffset() is None:
            raise ValueError("recorded_at_utc must be timezone-aware")
        timestamp = recorded_at_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            entries = self._load_on(connection)
            existing = next((item for item in entries if item.checkpoint_id == checkpoint_id), None)
            if existing is not None:
                if existing.report_sha256 != report_digest:
                    raise ValueError("checkpoint_id already exists with a different report digest")
                connection.execute("COMMIT")
                return existing

            sequence = len(entries) + 1
            previous_hash = entries[-1].checkpoint_hash if entries else "genesis"
            checkpoint_hash = self._hash(sequence, checkpoint_id, report_digest, timestamp, previous_hash)
            connection.execute(
                "INSERT INTO evidence_checkpoints "
                "(sequence, checkpoint_id, report_sha256, report_json, recorded_at_utc, previous_hash, checkpoint_hash) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (sequence, checkpoint_id, report_digest, report_json, timestamp,
                 previous_hash, checkpoint_hash),
            )
            connection.execute("COMMIT")
            return EvidenceCheckpoint(
                sequence, checkpoint_id, report_digest, report_json,
                datetime.fromisoformat(timestamp.replace("Z", "+00:00")),
                previous_hash, checkpoint_hash,
            )
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()
