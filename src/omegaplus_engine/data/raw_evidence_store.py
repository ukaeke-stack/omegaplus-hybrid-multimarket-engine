"""Durable append-only storage for captured provider response evidence."""
from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
import json
import sqlite3
from pathlib import Path

from omegaplus_engine.data.ingestion_boundary import IngestionBoundaryResult


def _utc(value: datetime) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _iso(value: datetime | date | None) -> str | None:
    return value.isoformat() if value is not None else None


class SQLiteRawEvidenceStore:
    """Persist exact response bytes, safe metadata and quarantine state immutably."""

    def __init__(self, database: str | Path) -> None:
        self.database = str(database)
        with self._connect() as db:
            db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS raw_response_evidence (
                evidence_id TEXT PRIMARY KEY,
                source_id TEXT NOT NULL,
                request_correlation_id TEXT NOT NULL,
                retrieved_at_utc TEXT NOT NULL,
                raw_body BLOB NOT NULL,
                body_sha256 TEXT NOT NULL,
                response_headers_json TEXT NOT NULL,
                published_at TEXT,
                published_precision TEXT,
                kickoff_at TEXT,
                kickoff_precision TEXT,
                chronology_accepted INTEGER NOT NULL CHECK(chronology_accepted IN (0,1)),
                quarantine_reason TEXT,
                persisted_at_utc TEXT NOT NULL,
                UNIQUE(source_id, request_correlation_id)
            );
            CREATE INDEX IF NOT EXISTS idx_raw_evidence_digest
                ON raw_response_evidence(source_id, body_sha256);
            CREATE TRIGGER IF NOT EXISTS raw_evidence_no_update
            BEFORE UPDATE ON raw_response_evidence BEGIN
                SELECT RAISE(ABORT,'raw response evidence is immutable');
            END;
            CREATE TRIGGER IF NOT EXISTS raw_evidence_no_delete
            BEFORE DELETE ON raw_response_evidence BEGIN
                SELECT RAISE(ABORT,'raw response evidence is immutable');
            END;
            """)

    def _connect(self):
        db = sqlite3.connect(self.database, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def persist(self, result: IngestionBoundaryResult, *, persisted_at_utc: datetime | None = None) -> dict[str, str]:
        if not isinstance(result, IngestionBoundaryResult):
            raise TypeError("result must be an IngestionBoundaryResult")
        evidence = result.evidence
        digest = hashlib.sha256(evidence.raw_body).hexdigest()
        if digest != evidence.body_sha256:
            raise ValueError("raw evidence digest does not match captured bytes")
        persisted_at = _utc(persisted_at_utc or datetime.now(timezone.utc))
        headers = json.dumps(list(evidence.response_headers), separators=(",", ":"), ensure_ascii=False)
        reason = result.chronology.quarantine_reason.value if result.chronology.quarantine_reason else None
        published = result.published_at
        kickoff = result.kickoff_at
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT evidence_id,body_sha256 FROM raw_response_evidence WHERE source_id=? AND request_correlation_id=?",
                (evidence.source_id, evidence.request_correlation_id),
            ).fetchone()
            if existing is not None:
                if existing["body_sha256"] != digest:
                    raise ValueError("conflicting reuse of provider request correlation ID")
                return {"status": "exact_replay", "evidence_id": existing["evidence_id"]}
            collision = db.execute(
                "SELECT 1 FROM raw_response_evidence WHERE evidence_id=?", (evidence.evidence_id,)
            ).fetchone()
            if collision is not None:
                raise ValueError("conflicting reuse of raw evidence identifier")
            db.execute(
                """INSERT INTO raw_response_evidence (
                    evidence_id,source_id,request_correlation_id,retrieved_at_utc,
                    raw_body,body_sha256,response_headers_json,published_at,
                    published_precision,kickoff_at,kickoff_precision,
                    chronology_accepted,quarantine_reason,persisted_at_utc
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (evidence.evidence_id, evidence.source_id, evidence.request_correlation_id,
                 _utc(evidence.retrieved_at_utc), sqlite3.Binary(evidence.raw_body), digest,
                 headers, _iso(published.value) if published else None,
                 published.precision if published else None,
                 _iso(kickoff.value) if kickoff else None,
                 kickoff.precision if kickoff else None, int(result.chronology.accepted),
                 reason, persisted_at),
            )
        return {"status": "evidence_persisted", "evidence_id": evidence.evidence_id}

    def get(self, evidence_id: str) -> dict[str, object] | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM raw_response_evidence WHERE evidence_id=?", (evidence_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        body = bytes(result["raw_body"])
        if hashlib.sha256(body).hexdigest() != result["body_sha256"]:
            raise ValueError("persisted raw evidence digest integrity check failed")
        result["raw_body"] = body
        result["response_headers"] = tuple(tuple(item) for item in json.loads(result.pop("response_headers_json")))
        return result

    def find_by_source_digest(self, source_id: str, body_sha256: str) -> tuple[dict[str, object], ...]:
        """Return integrity-checked evidence rows matching a provider and exact body digest."""
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("source_id must be non-empty")
        if not isinstance(body_sha256, str) or len(body_sha256) != 64:
            raise ValueError("body_sha256 must be a SHA-256 hex digest")
        try:
            int(body_sha256, 16)
        except ValueError as exc:
            raise ValueError("body_sha256 must be a SHA-256 hex digest") from exc
        with self._connect() as db:
            ids = db.execute(
                "SELECT evidence_id FROM raw_response_evidence WHERE source_id=? AND body_sha256=? ORDER BY persisted_at_utc,evidence_id",
                (source_id, body_sha256.lower()),
            ).fetchall()
        matches = []
        for row in ids:
            evidence = self.get(row["evidence_id"])
            if evidence is not None:
                matches.append(evidence)
        return tuple(matches)

    def list_quarantined(self, *, source_id: str | None = None) -> tuple[dict[str, object], ...]:
        query = ("SELECT evidence_id,source_id,request_correlation_id,retrieved_at_utc,"
                 "body_sha256,quarantine_reason FROM raw_response_evidence WHERE chronology_accepted=0")
        args: tuple[object, ...] = ()
        if source_id is not None:
            query += " AND source_id=?"
            args = (source_id,)
        query += " ORDER BY persisted_at_utc,evidence_id"
        with self._connect() as db:
            return tuple(dict(row) for row in db.execute(query, args).fetchall())

    def verify_integrity(self) -> bool:
        with self._connect() as db:
            rows = db.execute("SELECT raw_body,body_sha256 FROM raw_response_evidence").fetchall()
        return all(hashlib.sha256(bytes(row["raw_body"])).hexdigest() == row["body_sha256"] for row in rows)
