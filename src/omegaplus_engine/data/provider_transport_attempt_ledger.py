"""Durable request-level provider transport evidence.

Each HTTP response or transport failure is recorded as a separate immutable
attempt. Request-level failures are deliberately not attributed to fixtures.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping
from urllib.parse import urlparse


_SCHEMA = """
CREATE TABLE IF NOT EXISTS provider_transport_attempts (
    attempt_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL,
    retry_index INTEGER NOT NULL CHECK(retry_index >= 0),
    provider_id TEXT NOT NULL,
    request_started_at_utc TEXT NOT NULL,
    response_received_at_utc TEXT,
    ledger_recorded_at_utc TEXT NOT NULL,
    source_endpoint TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK(outcome IN ('http_response', 'transport_error', 'response_read_error')),
    http_status INTEGER,
    raw_payload_sha256 TEXT,
    raw_payload BLOB,
    error_code TEXT,
    provenance_json TEXT NOT NULL,
    collection_kind TEXT NOT NULL CHECK(collection_kind = 'prospective'),
    UNIQUE(request_id, retry_index)
);
CREATE INDEX IF NOT EXISTS idx_transport_request_attempts
ON provider_transport_attempts(request_id, retry_index);
CREATE TRIGGER IF NOT EXISTS provider_transport_no_update
BEFORE UPDATE ON provider_transport_attempts BEGIN
    SELECT RAISE(ABORT, 'provider transport attempts are append-only');
END;
CREATE TRIGGER IF NOT EXISTS provider_transport_no_delete
BEFORE DELETE ON provider_transport_attempts BEGIN
    SELECT RAISE(ABORT, 'provider transport attempts are append-only');
END;
"""


def _timestamp(value: datetime, field: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc).isoformat()


def _uuid(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty UUID string")
    try:
        parsed = uuid.UUID(value)
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError(f"{field} must be a UUID string") from exc
    if str(parsed) != value.lower():
        raise ValueError(f"{field} must use canonical UUID formatting")
    return str(parsed)


def _endpoint(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or any(c.isspace() for c in value):
        raise ValueError("source_endpoint must be a valid HTTPS URL")
    try:
        parsed = urlparse(value)
        hostname = parsed.hostname
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("source_endpoint must be a valid HTTPS URL") from exc
    if (
        parsed.scheme != "https" or not hostname
        or parsed.username is not None or parsed.password is not None
        or parsed.query or parsed.fragment
    ):
        raise ValueError("source_endpoint must omit credentials, query and fragment")
    return value


@dataclass(frozen=True, slots=True)
class ProviderTransportAttempt:
    """One response or connection-level failure from a provider request."""

    request_id: str
    retry_index: int
    provider_id: str
    request_started_at_utc: datetime
    ledger_recorded_at_utc: datetime
    source_endpoint: str
    response_received_at_utc: datetime | None = None
    http_status: int | None = None
    raw_payload: bytes | None = None
    error_code: str | None = None
    provenance: Mapping[str, str] | None = None
    attempt_id: str | None = None


class ProviderTransportAttemptLedger:
    """Append-only SQLite ledger for page/request-level retry evidence."""

    def __init__(self, database: str | Path):
        self.database = str(database)
        with self._connect() as db:
            db.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def append(self, attempt: ProviderTransportAttempt) -> str:
        if not isinstance(attempt, ProviderTransportAttempt):
            raise TypeError("attempt must be a ProviderTransportAttempt")
        request_id = _uuid(attempt.request_id, "request_id")
        attempt_id = (
            _uuid(attempt.attempt_id, "attempt_id")
            if attempt.attempt_id is not None else str(uuid.uuid4())
        )
        if isinstance(attempt.retry_index, bool) or not isinstance(attempt.retry_index, int) or attempt.retry_index < 0:
            raise ValueError("retry_index must be a non-negative integer")
        if not isinstance(attempt.provider_id, str) or not attempt.provider_id.strip():
            raise ValueError("provider_id must be a non-empty string")
        endpoint = _endpoint(attempt.source_endpoint)
        started = _timestamp(attempt.request_started_at_utc, "request_started_at_utc")
        recorded = _timestamp(attempt.ledger_recorded_at_utc, "ledger_recorded_at_utc")
        received = (
            _timestamp(attempt.response_received_at_utc, "response_received_at_utc")
            if attempt.response_received_at_utc is not None else None
        )
        start_dt = datetime.fromisoformat(started)
        recorded_dt = datetime.fromisoformat(recorded)
        received_dt = datetime.fromisoformat(received) if received else None
        if start_dt > recorded_dt or (received_dt and (start_dt > received_dt or received_dt > recorded_dt)):
            raise ValueError("transport timestamps are not in chronological order")

        status = attempt.http_status
        if status is not None and (
            isinstance(status, bool) or not isinstance(status, int) or not 100 <= status <= 599
        ):
            raise ValueError("http_status must be an integer between 100 and 599")
        if attempt.raw_payload is not None and not isinstance(attempt.raw_payload, bytes):
            raise TypeError("raw_payload must be exact response bytes")
        if attempt.provenance is None:
            provenance: Mapping[str, str] = {}
        else:
            provenance = attempt.provenance
        if not isinstance(provenance, Mapping) or any(
            not isinstance(k, str) or not k.strip() or not isinstance(v, str)
            for k, v in provenance.items()
        ):
            raise ValueError("provenance must be a string-to-string mapping")

        if status is None:
            if received is not None or attempt.raw_payload is not None:
                raise ValueError("transport errors cannot claim an HTTP response")
            if not isinstance(attempt.error_code, str) or not attempt.error_code.strip():
                raise ValueError("transport errors require a non-empty error_code")
            outcome = "transport_error"
        elif received is None:
            raise ValueError("HTTP responses require response_received_at_utc")
        elif attempt.raw_payload is None:
            if not isinstance(attempt.error_code, str) or not attempt.error_code.startswith("response_read_"):
                raise ValueError("missing HTTP response bytes require a response_read_error code")
            outcome = "response_read_error"
        else:
            if not isinstance(attempt.raw_payload, bytes):
                raise ValueError("HTTP responses require exact response bytes")
            if status >= 400 and (
                not isinstance(attempt.error_code, str) or not attempt.error_code.strip()
            ):
                raise ValueError("HTTP error responses require a non-empty error_code")
            outcome = "http_response"

        payload = attempt.raw_payload
        digest = hashlib.sha256(payload).hexdigest() if payload is not None else None
        provenance_json = json.dumps(dict(provenance), sort_keys=True, separators=(",", ":"))
        with self._connect() as db:
            # Serialize sequence validation and insertion so concurrent writers
            # cannot create duplicate or out-of-order retry indexes.
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute(
                "SELECT MAX(retry_index) FROM provider_transport_attempts WHERE request_id=?",
                (request_id,),
            ).fetchone()[0]
            expected_index = 0 if previous is None else previous + 1
            if attempt.retry_index != expected_index:
                raise ValueError(
                    f"retry_index must be the next sequential index ({expected_index})"
                )
            db.execute(
                """INSERT INTO provider_transport_attempts (
                    attempt_id, request_id, retry_index, provider_id,
                    request_started_at_utc, response_received_at_utc,
                    ledger_recorded_at_utc, source_endpoint, outcome, http_status,
                    raw_payload_sha256, raw_payload, error_code, provenance_json,
                    collection_kind
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'prospective')""",
                (
                    attempt_id, request_id, attempt.retry_index, attempt.provider_id,
                    started, received, recorded, endpoint, outcome, status, digest,
                    sqlite3.Binary(payload) if payload is not None else None,
                    attempt.error_code, provenance_json,
                ),
            )
        return attempt_id

    def attempts(self, request_id: str) -> tuple[dict, ...]:
        identifier = _uuid(request_id, "request_id")
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM provider_transport_attempts
                   WHERE request_id=? ORDER BY retry_index""",
                (identifier,),
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def recent(self, limit: int = 100) -> tuple[dict, ...]:
        """Return the newest request attempts for operational diagnostics."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be an integer between 1 and 1000")
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM provider_transport_attempts
                   ORDER BY ledger_recorded_at_utc DESC, request_id, retry_index
                   LIMIT ?""",
                (limit,),
            ).fetchall()
        return tuple(dict(row) for row in rows)
