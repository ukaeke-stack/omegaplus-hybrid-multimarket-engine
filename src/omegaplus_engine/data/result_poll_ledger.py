"""Prospective, append-only result-poll lifecycle evidence.

This store records transport-boundary timing and provider result-state observations.
It deliberately does not infer publication timestamps or make historical backfills
eligible for point-in-time training.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping


_SCHEMA_VERSION = 2
_STATES = {"not_settled", "completed", "corrected", "postponed", "abandoned", "unknown"}
_SCHEMA = """
CREATE TABLE IF NOT EXISTS result_poll_attempts (
    poll_id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE,
    attempt_fingerprint TEXT,
    schema_version INTEGER NOT NULL,
    provider_id TEXT NOT NULL,
    provider_fixture_id TEXT NOT NULL,
    canonical_fixture_id TEXT,
    request_started_at_utc TEXT NOT NULL,
    response_received_at_utc TEXT,
    append_started_at_utc TEXT NOT NULL,
    transport_elapsed_seconds REAL,
    source_endpoint TEXT NOT NULL,
    http_status INTEGER,
    raw_payload_sha256 TEXT,
    raw_payload BLOB,
    result_state TEXT NOT NULL,
    provenance_json TEXT NOT NULL,
    collection_kind TEXT NOT NULL CHECK(collection_kind IN ('prospective', 'historical_backfill')),
    error_code TEXT,
    clock_domain_id TEXT,
    monotonic_received REAL,
    UNIQUE(provider_id, provider_fixture_id, poll_id)
);
CREATE INDEX IF NOT EXISTS idx_result_poll_fixture_time
ON result_poll_attempts(provider_id, provider_fixture_id, response_received_at_utc);
CREATE TRIGGER IF NOT EXISTS result_poll_no_update
BEFORE UPDATE ON result_poll_attempts BEGIN
    SELECT RAISE(ABORT, 'result poll attempts are append-only');
END;
CREATE TRIGGER IF NOT EXISTS result_poll_no_delete
BEFORE DELETE ON result_poll_attempts BEGIN
    SELECT RAISE(ABORT, 'result poll attempts are append-only');
END;
"""


def _utc(value: datetime, field: str) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat()


def _endpoint(value: str) -> None:
    from urllib.parse import urlparse
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("source_endpoint must be an HTTPS URL")


@dataclass(frozen=True, slots=True)
class ResultPollResponse:
    """Transport result. The raw body must be the exact bytes returned by transport."""
    http_status: int
    raw_payload: bytes
    result_state: str


@dataclass(frozen=True, slots=True)
class ResultAvailabilityInterval:
    last_not_settled_at_utc: str | None
    first_completed_at_utc: str | None
    interval_seconds: float | None
    first_completed_is_upper_bound: bool = True
    status: str = "insufficient_evidence"
    reason: str | None = None


class ResultPollLedger:
    """SQLite append-only ledger for prospective poll attempts and state changes."""

    def __init__(self, database: str | Path):
        self.database = str(database)
        with self._connect() as db:
            db.executescript(_SCHEMA)
            columns = {row[1] for row in db.execute("PRAGMA table_info(result_poll_attempts)")}
            # Explicit additive v1 -> v2 migration. Legacy rows remain NULL.
            if "clock_domain_id" not in columns:
                db.execute("ALTER TABLE result_poll_attempts ADD COLUMN clock_domain_id TEXT")
            if "monotonic_received" not in columns:
                db.execute("ALTER TABLE result_poll_attempts ADD COLUMN monotonic_received REAL")
            db.execute("CREATE TABLE IF NOT EXISTS result_poll_schema_meta (schema_version INTEGER NOT NULL)")
            meta = db.execute("SELECT schema_version FROM result_poll_schema_meta LIMIT 1").fetchone()
            if meta is None:
                db.execute("INSERT INTO result_poll_schema_meta(schema_version) VALUES (?)", (_SCHEMA_VERSION,))
            elif meta[0] > _SCHEMA_VERSION:
                raise RuntimeError("result poll ledger schema is newer than this application")
            else:
                db.execute("UPDATE result_poll_schema_meta SET schema_version=?", (_SCHEMA_VERSION,))

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def append(
        self, *, provider_id: str, provider_fixture_id: str,
        canonical_fixture_id: str | None,
        request_started_at_utc: datetime, response_received_at_utc: datetime | None,
        append_started_at_utc: datetime, source_endpoint: str,
        http_status: int | None, raw_payload: bytes | None, result_state: str,
        provenance: Mapping[str, str], collection_kind: str = "prospective",
        error_code: str | None = None, poll_id: str | None = None,
        idempotency_key: str | None = None,
        transport_elapsed_seconds: float | None = None,
        clock_domain_id: str | None = None,
        monotonic_received: float | None = None,
    ) -> str:
        for value, field in ((provider_id, "provider_id"),
                             (provider_fixture_id, "provider_fixture_id")):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} cannot be empty")
        _endpoint(source_endpoint)
        started = _utc(request_started_at_utc, "request_started_at_utc")
        received = (
            _utc(response_received_at_utc, "response_received_at_utc")
            if response_received_at_utc is not None else None
        )
        recorded = _utc(append_started_at_utc, "append_started_at_utc")
        if transport_elapsed_seconds is not None and (isinstance(transport_elapsed_seconds, bool) or not isinstance(transport_elapsed_seconds, (int, float)) or not math.isfinite(transport_elapsed_seconds) or transport_elapsed_seconds < 0):
            raise ValueError("transport_elapsed_seconds must be a non-negative number")
        if clock_domain_id is not None and (not isinstance(clock_domain_id, str) or not clock_domain_id.strip()):
            raise ValueError("clock_domain_id must be a non-empty stable identifier")
        if monotonic_received is not None and (isinstance(monotonic_received, bool) or not isinstance(monotonic_received, (int, float)) or not math.isfinite(monotonic_received)):
            raise ValueError("monotonic_received must be a finite monotonic sample")
        if (clock_domain_id is None) != (monotonic_received is None):
            raise ValueError("clock_domain_id and monotonic_received must be supplied together")
        if result_state not in _STATES and result_state != "poll_error":
            raise ValueError("unsupported result_state")
        if collection_kind not in {"prospective", "historical_backfill"}:
            raise ValueError("collection_kind must be prospective or historical_backfill")
        if http_status is not None and (isinstance(http_status, bool) or not 100 <= http_status <= 599):
            raise ValueError("http_status must be between 100 and 599")
        if raw_payload is not None and not isinstance(raw_payload, bytes):
            raise TypeError("raw_payload must be exact response bytes or None")
        if result_state == "poll_error":
            if not error_code:
                raise ValueError("failed polls require an error_code")
            if http_status is None and raw_payload is not None:
                raise ValueError("attempts without an HTTP status cannot claim a response payload")
            if http_status is not None and response_received_at_utc is None:
                raise ValueError("HTTP failures require a response receipt timestamp")
        elif error_code is not None or http_status is None or not 200 <= http_status < 300 or not raw_payload:
            raise ValueError("successful observations require a 2xx status and non-empty raw payload")
        if canonical_fixture_id is not None and not canonical_fixture_id.strip():
            raise ValueError("canonical_fixture_id must be non-empty when supplied")
        if not isinstance(provenance, Mapping) or any(
            not isinstance(k, str) or not isinstance(v, str) or not k.strip()
            for k, v in provenance.items()
        ):
            raise ValueError("provenance must be a string-to-string mapping")
        payload = raw_payload
        digest = hashlib.sha256(payload).hexdigest() if payload is not None else None
        if idempotency_key is not None and (not isinstance(idempotency_key, str) or not idempotency_key.strip()):
            raise ValueError("idempotency_key must be a non-empty stable string")
        fingerprint_material = json.dumps({"provider_id":provider_id,"provider_fixture_id":provider_fixture_id,"canonical_fixture_id":canonical_fixture_id,"request_started_at_utc":started,"response_received_at_utc":received,"source_endpoint":source_endpoint,"http_status":http_status,"raw_payload_sha256":digest,"result_state":result_state,"collection_kind":collection_kind,"error_code":error_code,"clock_domain_id":clock_domain_id,"monotonic_received":monotonic_received}, sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(fingerprint_material.encode()).hexdigest()
        identifier = poll_id or str(uuid.uuid4())
        try:
            uuid.UUID(identifier)
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("poll_id must be a UUID") from exc
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if idempotency_key is not None:
                existing = db.execute("SELECT poll_id, attempt_fingerprint FROM result_poll_attempts WHERE idempotency_key=?", (idempotency_key,)).fetchone()
                if existing is not None:
                    if existing["attempt_fingerprint"] != fingerprint:
                        raise ValueError("idempotency key was reused for a different logical attempt")
                    return existing["poll_id"]
            db.execute(
                """INSERT INTO result_poll_attempts (
                    poll_id, idempotency_key, attempt_fingerprint, schema_version, provider_id, provider_fixture_id,
                    canonical_fixture_id, request_started_at_utc,
                    response_received_at_utc, append_started_at_utc, transport_elapsed_seconds,
                    source_endpoint, http_status, raw_payload_sha256, raw_payload,
                    result_state, provenance_json, collection_kind, error_code,
                    clock_domain_id, monotonic_received
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (identifier, idempotency_key, fingerprint, _SCHEMA_VERSION, provider_id, provider_fixture_id,
                 canonical_fixture_id, started, received, recorded, transport_elapsed_seconds, source_endpoint,
                 http_status, digest, sqlite3.Binary(payload) if payload is not None else None,
                 result_state, json.dumps(dict(provenance), sort_keys=True, separators=(",", ":")),
                 collection_kind, error_code, clock_domain_id, monotonic_received),
            )
        return identifier

    def availability_interval(
        self, provider_id: str, provider_fixture_id: str
    ) -> ResultAvailabilityInterval:
        """Return an availability bracket only when durable monotonic evidence proves order."""
        from .result_poll_ordering import TimedResultObservation, derive_ordered_availability

        with self._connect() as db:
            rows = db.execute(
                """SELECT response_received_at_utc, result_state, clock_domain_id, monotonic_received
                   FROM result_poll_attempts
                   WHERE provider_id=? AND provider_fixture_id=?
                     AND collection_kind='prospective'""",
                (provider_id, provider_fixture_id),
            ).fetchall()
        observations = [
            TimedResultObservation(row["result_state"], row["response_received_at_utc"],
                                   row["clock_domain_id"], row["monotonic_received"])
            for row in rows
        ]
        result = derive_ordered_availability(observations)
        return ResultAvailabilityInterval(
            last_not_settled_at_utc=result.last_not_settled_at_utc,
            first_completed_at_utc=result.first_completed_at_utc,
            interval_seconds=result.interval_seconds,
            status=result.status, reason=result.reason,
        )

    def attempts(self, provider_id: str, provider_fixture_id: str) -> tuple[dict, ...]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM result_poll_attempts
                   WHERE provider_id=? AND provider_fixture_id=?
                   ORDER BY response_received_at_utc, append_started_at_utc, poll_id""",
                (provider_id, provider_fixture_id),
            ).fetchall()
        return tuple(dict(row) for row in rows)


def execute_result_poll(
    ledger: ResultPollLedger, *, provider_id: str, provider_fixture_id: str,
    canonical_fixture_id: str | None, source_endpoint: str,
    transport: Callable[[], ResultPollResponse],
    clock: Callable[[], datetime],
    provenance: Mapping[str, str],
    idempotency_key: str | None = None,
    monotonic_clock: Callable[[], float] = time.monotonic,
    clock_domain_id: str | None = None,
) -> str:
    """Measure request start/receipt immediately around transport invocation.

    Failed transports are persisted as attempts without treating exception text or
    an absent body as a successful result observation; the original exception is
    re-raised after the failure record is durable.
    """
    started_mono = monotonic_clock()
    started = clock()
    if started.tzinfo is None or started.utcoffset() is None:
        raise ValueError("request clock must return timezone-aware timestamps")
    try:
        response = transport()
    except Exception as exc:
        # A transport exception means no HTTP response was received. Record only
        # when the failed attempt was durably entered in the ledger.
        recorded = clock()
        ledger.append(
            provider_id=provider_id, provider_fixture_id=provider_fixture_id,
            canonical_fixture_id=canonical_fixture_id,
            request_started_at_utc=started, response_received_at_utc=None,
            append_started_at_utc=recorded, source_endpoint=source_endpoint,
            http_status=None, raw_payload=None, result_state="poll_error",
            provenance=provenance, error_code=type(exc).__name__,
            idempotency_key=idempotency_key,
        )
        raise
    received_mono = monotonic_clock()
    received = clock()
    recorded = clock()
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (started_mono, received_mono)):
        ledger.append(
            provider_id=provider_id, provider_fixture_id=provider_fixture_id,
            canonical_fixture_id=canonical_fixture_id,
            request_started_at_utc=started, response_received_at_utc=received,
            append_started_at_utc=recorded, source_endpoint=source_endpoint,
            http_status=None, raw_payload=None, result_state="poll_error",
            provenance=provenance, error_code="invalid_monotonic_clock_sample",
            idempotency_key=idempotency_key,
        )
        raise ValueError("monotonic clock must return finite numeric values")
    elapsed = received_mono - started_mono
    if elapsed < 0:
        ledger.append(
            provider_id=provider_id, provider_fixture_id=provider_fixture_id,
            canonical_fixture_id=canonical_fixture_id,
            request_started_at_utc=started, response_received_at_utc=received,
            append_started_at_utc=recorded, source_endpoint=source_endpoint,
            http_status=None, raw_payload=None, result_state="poll_error",
            provenance=provenance, error_code="monotonic_clock_moved_backwards",
            idempotency_key=idempotency_key,
        )
        raise ValueError("monotonic clock moved backwards")
    if not isinstance(response, ResultPollResponse):
        ledger.append(
            provider_id=provider_id, provider_fixture_id=provider_fixture_id,
            canonical_fixture_id=canonical_fixture_id,
            request_started_at_utc=started, response_received_at_utc=received,
            append_started_at_utc=recorded, source_endpoint=source_endpoint,
            http_status=None, raw_payload=None, result_state="poll_error",
            provenance=provenance, error_code="invalid_transport_response",
            idempotency_key=idempotency_key, transport_elapsed_seconds=elapsed,
            clock_domain_id=clock_domain_id, monotonic_received=(received_mono if clock_domain_id is not None else None),
        )
        raise TypeError("transport must return ResultPollResponse")
    if isinstance(response.http_status, bool) or not isinstance(response.http_status, int) or not 100 <= response.http_status <= 599 or not isinstance(response.raw_payload, bytes):
        ledger.append(
            provider_id=provider_id, provider_fixture_id=provider_fixture_id,
            canonical_fixture_id=canonical_fixture_id,
            request_started_at_utc=started, response_received_at_utc=received,
            append_started_at_utc=recorded, source_endpoint=source_endpoint,
            http_status=None, raw_payload=None, result_state="poll_error",
            provenance=provenance, error_code="malformed_response_fields",
            idempotency_key=idempotency_key, transport_elapsed_seconds=elapsed,
        )
        raise ValueError("transport response has invalid status or payload fields")
    if not 200 <= response.http_status < 300:
        return ledger.append(
            provider_id=provider_id, provider_fixture_id=provider_fixture_id,
            canonical_fixture_id=canonical_fixture_id,
            request_started_at_utc=started, response_received_at_utc=received,
            append_started_at_utc=recorded, source_endpoint=source_endpoint,
            http_status=response.http_status, raw_payload=response.raw_payload,
            result_state="poll_error", provenance=provenance,
            error_code=f"http_status_{response.http_status}",
            idempotency_key=idempotency_key, transport_elapsed_seconds=elapsed,
        )
    # Preserve the raw provider response even when its parsed state is new,
    # malformed or not a string. Unknown state is evidence, not a dropped poll.
    recognized_state = (
        response.result_state
        if isinstance(response.result_state, str) and response.result_state in _STATES
        else "unknown"
    )
    poll_provenance = dict(provenance)
    if recognized_state == "unknown" and response.result_state != "unknown":
        poll_provenance["state_mapping"] = "unrecognized_provider_state_to_unknown"
    return ledger.append(
        provider_id=provider_id, provider_fixture_id=provider_fixture_id,
        canonical_fixture_id=canonical_fixture_id,
        request_started_at_utc=started, response_received_at_utc=received,
        append_started_at_utc=recorded, source_endpoint=source_endpoint,
        http_status=response.http_status, raw_payload=response.raw_payload,
        result_state=recognized_state, provenance=poll_provenance,
        idempotency_key=idempotency_key, transport_elapsed_seconds=elapsed,
        clock_domain_id=clock_domain_id, monotonic_received=(received_mono if clock_domain_id is not None else None),
    )


def execute_linux_result_poll(
    ledger: ResultPollLedger, **kwargs
) -> str:
    """Execute a poll using the host's verified Linux monotonic clock domain.

    Identity is resolved before transport invocation. If the host boot identity
    cannot be established, no provider request is made. This is an offline-safe
    integration entry point; enabling any collector remains a separate gate.
    """
    from .clock_domain import linux_monotonic_clock_domain_id

    if "clock_domain_id" in kwargs:
        raise TypeError("clock_domain_id is managed by execute_linux_result_poll")
    domain_id = linux_monotonic_clock_domain_id()
    return execute_result_poll(ledger, clock_domain_id=domain_id, **kwargs)
