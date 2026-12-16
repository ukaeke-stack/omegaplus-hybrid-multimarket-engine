"""Append-only SQLite storage for authenticated provider result evidence."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import sqlite3
import threading

from omegaplus_engine.data.result_evidence import VerifiedProviderPayload


def _stamp(value: datetime, field: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class StoredResultEvidence:
    evidence_id: int
    source_id: str
    key_id: str
    provider_timestamp: datetime
    verified_at_utc: datetime
    payload_sha256: str
    raw_body: bytes
    inserted_at_utc: datetime
    timestamp_header: str | None
    signature_hex: str | None


class ImmutableResultEvidenceStore:
    """Persist verifier-produced evidence; identical retries are idempotent."""

    def __init__(self, database: str | Path, *, timeout_seconds: float = 10.0) -> None:
        if (not isinstance(timeout_seconds, (int, float)) or isinstance(timeout_seconds, bool)
                or timeout_seconds <= 0):
            raise ValueError("timeout_seconds must be positive")
        self.database = str(database)
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.database, timeout=float(timeout_seconds),
                                   isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute(f"PRAGMA busy_timeout = {int(timeout_seconds * 1000)}")
        if self.database != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
            self._db.execute("PRAGMA synchronous = FULL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS result_evidence (
                evidence_id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id TEXT NOT NULL,
                key_id TEXT NOT NULL,
                provider_timestamp TEXT NOT NULL,
                verified_at_utc TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                raw_body BLOB NOT NULL,
                inserted_at_utc TEXT NOT NULL,
                timestamp_header TEXT,
                signature_hex TEXT,
                UNIQUE(source_id, payload_sha256)
            );
            CREATE INDEX IF NOT EXISTS idx_result_evidence_source_time
                ON result_evidence(source_id, provider_timestamp);
        """)
        # Existing databases are upgraded in place. Legacy rows remain readable
        # for audit but cannot cross the new cryptographic normalization boundary.
        columns = {row["name"] for row in self._db.execute("PRAGMA table_info(result_evidence)")}
        if "timestamp_header" not in columns:
            self._db.execute("ALTER TABLE result_evidence ADD COLUMN timestamp_header TEXT")
        if "signature_hex" not in columns:
            self._db.execute("ALTER TABLE result_evidence ADD COLUMN signature_hex TEXT")
        self._db.executescript("""
            CREATE TRIGGER IF NOT EXISTS result_evidence_no_update
                BEFORE UPDATE ON result_evidence
                BEGIN SELECT RAISE(ABORT, 'result evidence is append-only'); END;
            CREATE TRIGGER IF NOT EXISTS result_evidence_no_delete
                BEFORE DELETE ON result_evidence
                BEGIN SELECT RAISE(ABORT, 'result evidence is append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self) -> "ImmutableResultEvidenceStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @staticmethod
    def _row(row: sqlite3.Row) -> StoredResultEvidence:
        return StoredResultEvidence(
            evidence_id=row["evidence_id"], source_id=row["source_id"],
            key_id=row["key_id"], provider_timestamp=_parse(row["provider_timestamp"]),
            verified_at_utc=_parse(row["verified_at_utc"]),
            payload_sha256=row["payload_sha256"], raw_body=bytes(row["raw_body"]),
            inserted_at_utc=_parse(row["inserted_at_utc"]),
            timestamp_header=row["timestamp_header"], signature_hex=row["signature_hex"],
        )

    def persist(self, evidence: VerifiedProviderPayload, *,
                inserted_at_utc: datetime | None = None) -> StoredResultEvidence:
        if not isinstance(evidence, VerifiedProviderPayload):
            raise ValueError("evidence must be produced by HMACResultEvidenceVerifier")
        if not evidence.source_id.strip() or not evidence.key_id.strip():
            raise ValueError("verified evidence must have source and key identities")
        if not isinstance(evidence.raw_body, bytes) or not evidence.raw_body:
            raise ValueError("verified evidence must retain exact raw response bytes")
        if (not isinstance(evidence.timestamp_header, str) or not evidence.timestamp_header
                or not isinstance(evidence.signature_hex, str) or not evidence.signature_hex):
            raise ValueError("verified evidence must retain original signature inputs")
        expected = "sha256:" + hashlib.sha256(evidence.raw_body).hexdigest()
        if evidence.payload_sha256 != expected:
            raise ValueError("verified evidence body does not match its SHA-256 fingerprint")
        values = (
            evidence.source_id, evidence.key_id,
            _stamp(evidence.provider_timestamp, "provider_timestamp"),
            _stamp(evidence.verified_at_utc, "verified_at_utc"),
            evidence.payload_sha256, sqlite3.Binary(evidence.raw_body),
            _stamp(inserted_at_utc or datetime.now(timezone.utc), "inserted_at_utc"),
            evidence.timestamp_header, evidence.signature_hex.lower(),
        )
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.execute(
                    """INSERT OR IGNORE INTO result_evidence
                    (source_id, key_id, provider_timestamp, verified_at_utc,
                     payload_sha256, raw_body, inserted_at_utc, timestamp_header, signature_hex)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""", values)
                row = self._db.execute(
                    "SELECT * FROM result_evidence WHERE source_id = ? AND payload_sha256 = ?",
                    (evidence.source_id, evidence.payload_sha256)).fetchone()
                if row is None or bytes(row["raw_body"]) != evidence.raw_body:
                    raise RuntimeError("evidence insert failed or stored body integrity check failed")
                if (row["key_id"] != evidence.key_id
                        or row["timestamp_header"] != evidence.timestamp_header
                        or row["signature_hex"] != evidence.signature_hex.lower()):
                    raise RuntimeError("idempotent evidence conflicts with stored signature provenance")
                self._db.commit()
                return self._row(row)
            except Exception:
                self._db.rollback()
                raise

    def get(self, evidence_id: int) -> StoredResultEvidence | None:
        if isinstance(evidence_id, bool) or not isinstance(evidence_id, int) or evidence_id < 1:
            raise ValueError("evidence_id must be a positive integer")
        with self._lock:
            row = self._db.execute("SELECT * FROM result_evidence WHERE evidence_id = ?",
                                   (evidence_id,)).fetchone()
            return self._row(row) if row is not None else None

    def list_for_source(self, source_id: str, *, limit: int = 100) -> tuple[StoredResultEvidence, ...]:
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("source_id must be non-empty")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be an integer between 1 and 1000")
        with self._lock:
            rows = self._db.execute(
                """SELECT * FROM result_evidence WHERE source_id = ?
                ORDER BY evidence_id DESC LIMIT ?""", (source_id.strip(), limit)).fetchall()
            return tuple(self._row(row) for row in rows)
