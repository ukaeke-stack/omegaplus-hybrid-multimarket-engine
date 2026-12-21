"""Prospective, append-only result-poll lifecycle evidence.

This store records transport-boundary timing and provider result-state observations.
It deliberately does not infer publication timestamps or make historical backfills
eligible for point-in-time training.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping


_SCHEMA_VERSION = 3
_STATES = {"not_settled", "completed", "corrected", "postponed", "abandoned", "unknown"}
_SCHEMA = """
CREATE TABLE IF NOT EXISTS result_poll_attempts (
    poll_id TEXT PRIMARY KEY,
    schema_version INTEGER NOT NULL,
    provider_id TEXT NOT NULL,
    provider_fixture_id TEXT NOT NULL,
    canonical_fixture_id TEXT,
    request_started_at_utc TEXT NOT NULL,
    response_received_at_utc TEXT,
    ledger_append_started_at_utc TEXT,
    transport_elapsed_ns INTEGER,
    response_headers_json TEXT NOT NULL DEFAULT '{}',
    source_endpoint TEXT NOT NULL,
    http_status INTEGER,
    raw_payload_sha256 TEXT,
    raw_payload BLOB,
    result_state TEXT NOT NULL,
    provenance_json TEXT NOT NULL,
    collection_kind TEXT NOT NULL CHECK(collection_kind IN ('prospective', 'historical_backfill')),
    error_code TEXT,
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


class ResultPollLedger:
    """SQLite append-only ledger for prospective poll attempts and state changes."""

    def __init__(self, database: str | Path):
        self.database = str(database)
        with self._connect() as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(_SCHEMA)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(result_poll_attempts)")}
            if "ledger_recorded_at_utc" in columns and "ledger_append_started_at_utc" not in columns:
                db.execute(
                    "ALTER TABLE result_poll_attempts "
                    "RENAME COLUMN ledger_recorded_at_utc TO ledger_append_started_at_utc"
                )
                columns.remove("ledger_recorded_at_utc")
                columns.add("ledger_append_started_at_utc")
            if "transport_elapsed_ns" not in columns:
                db.execute("ALTER TABLE result_poll_attempts ADD COLUMN transport_elapsed_ns INTEGER")
            if "response_headers_json" not in columns:
                db.execute(
                    "ALTER TABLE result_poll_attempts "
                    "ADD COLUMN response_headers_json TEXT NOT NULL DEFAULT '{}'"
                )
            self._migrate_nullable_timestamps(db)

    @staticmethod
    def _migrate_nullable_timestamps(db: sqlite3.Connection) -> None:
        info = {row["name"]: row for row in db.execute("PRAGMA table_info(result_poll_attempts)")}
        required = {"response_received_at_utc", "ledger_append_started_at_utc"}
        if not required.issubset(info):
            raise RuntimeError("result poll ledger schema is missing timestamp columns")
        if not any(info[name]["notnull"] for name in required):
            return

        objects = db.execute(
            "SELECT type, name, sql FROM sqlite_master "
            "WHERE tbl_name='result_poll_attempts' AND type IN ('index','trigger') "
            "AND sql IS NOT NULL ORDER BY type, name"
        ).fetchall()
        columns = [row["name"] for row in db.execute("PRAGMA table_info(result_poll_attempts)")]
        table_sql = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='result_poll_attempts'"
        ).fetchone()["sql"]
        if not table_sql:
            raise RuntimeError("result_poll_attempts table definition is unavailable")
        rebuilt_sql = table_sql.replace(
            "response_received_at_utc TEXT NOT NULL", "response_received_at_utc TEXT"
        ).replace(
            "ledger_append_started_at_utc TEXT NOT NULL", "ledger_append_started_at_utc TEXT"
        )
        if rebuilt_sql == table_sql:
            raise RuntimeError("cannot safely derive nullable timestamp schema")
        original_count = db.execute("SELECT COUNT(*) FROM result_poll_attempts").fetchone()[0]
        db.execute("BEGIN IMMEDIATE")
        try:
            for obj in objects:
                db.execute(f'DROP {obj["type"].upper()} "{obj["name"]}"')
            db.execute("ALTER TABLE result_poll_attempts RENAME TO result_poll_attempts__v2_backup")
            db.execute(rebuilt_sql)
            names = ", ".join('"' + name.replace('"', '""') + '"' for name in columns)
            db.execute(
                f"INSERT INTO result_poll_attempts ({names}) "
                f"SELECT {names} FROM result_poll_attempts__v2_backup"
            )
            db.execute("DROP TABLE result_poll_attempts__v2_backup")
            for obj in objects:
                db.execute(obj["sql"])

            legacy_capture_table = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='result_poll_capture_failures'"
            ).fetchone()
            legacy_capture_count = 0
            if legacy_capture_table:
                legacy_rows = db.execute(
                    "SELECT * FROM result_poll_capture_failures ORDER BY rowid"
                ).fetchall()
                for row in legacy_rows:
                    db.execute(
                        """INSERT INTO result_poll_attempts (
                            poll_id, schema_version, provider_id, provider_fixture_id,
                            canonical_fixture_id, request_started_at_utc,
                            response_received_at_utc, ledger_append_started_at_utc,
                            transport_elapsed_ns, response_headers_json, source_endpoint,
                            http_status, raw_payload_sha256, raw_payload, result_state,
                            provenance_json, collection_kind, error_code
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'poll_error',
                                  '{"capture_failure":"true"}', 'prospective', ?)""",
                        (row["poll_id"], row["schema_version"], row["provider_id"],
                         row["provider_fixture_id"], row["canonical_fixture_id"],
                         row["request_started_at_utc"], row["response_received_at_utc"],
                         row["ledger_append_started_at_utc"], row["transport_elapsed_ns"],
                         row["response_headers_json"], row["source_endpoint"], row["http_status"],
                         row["raw_payload_sha256"], row["raw_payload"], row["error_code"]),
                    )
                legacy_capture_count = len(legacy_rows)
                legacy_triggers = db.execute(
                    "SELECT name FROM sqlite_master WHERE type='trigger' "
                    "AND tbl_name='result_poll_capture_failures'"
                ).fetchall()
                for trigger in legacy_triggers:
                    db.execute(f'DROP TRIGGER "{trigger["name"]}"')
                db.execute("DROP TABLE result_poll_capture_failures")

            actual = {row["name"]: row for row in db.execute("PRAGMA table_info(result_poll_attempts)")}
            if any(actual[name]["notnull"] for name in required):
                raise RuntimeError("nullable timestamp migration verification failed")
            migrated_count = db.execute("SELECT COUNT(*) FROM result_poll_attempts").fetchone()[0]
            if migrated_count != original_count + legacy_capture_count:
                raise RuntimeError("nullable timestamp migration changed the row count")
            recreated = {
                (row["type"], row["name"])
                for row in db.execute(
                    "SELECT type, name FROM sqlite_master "
                    "WHERE tbl_name='result_poll_attempts' AND type IN ('index','trigger')"
                )
            }
            expected = {(obj["type"], obj["name"]) for obj in objects}
            if not expected.issubset(recreated):
                raise RuntimeError("nullable timestamp migration did not restore all indexes/triggers")
            db.commit()
        except Exception:
            db.rollback()
            raise

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def append(
        self, *, provider_id: str, provider_fixture_id: str,
        canonical_fixture_id: str | None,
        request_started_at_utc: datetime, response_received_at_utc: datetime | None,
        ledger_append_started_at_utc: datetime | None, source_endpoint: str,
        http_status: int | None, raw_payload: bytes | None, result_state: str,
        provenance: Mapping[str, str], collection_kind: str = "prospective",
        error_code: str | None = None, poll_id: str | None = None,
        transport_elapsed_ns: int | None = None,
        response_headers: Mapping[str, str] | None = None,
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
        append_started = (
            _utc(ledger_append_started_at_utc, "ledger_append_started_at_utc")
            if ledger_append_started_at_utc is not None else None
        )
        wall_clock_order_valid = (
            received is not None and append_started is not None
            and request_started_at_utc.astimezone(timezone.utc)
            <= response_received_at_utc.astimezone(timezone.utc)
            <= ledger_append_started_at_utc.astimezone(timezone.utc)
        )
        if (received is None or append_started is None) and result_state != "poll_error":
            raise ValueError("missing timestamps are permitted only for failed polls")
        if not wall_clock_order_valid and result_state != "poll_error":
            raise ValueError("successful observation has inconsistent wall-clock ordering")
        if transport_elapsed_ns is not None and (
            isinstance(transport_elapsed_ns, bool) or not isinstance(transport_elapsed_ns, int)
            or transport_elapsed_ns < 0
        ):
            raise ValueError("transport_elapsed_ns must be a non-negative integer or None")
        if not isinstance(result_state, str) or (result_state not in _STATES and result_state != "poll_error"):
            raise ValueError("unsupported result_state")
        if collection_kind not in {"prospective", "historical_backfill"}:
            raise ValueError("collection_kind must be prospective or historical_backfill")
        if http_status is not None and (
            isinstance(http_status, bool) or not isinstance(http_status, int)
            or not 100 <= http_status <= 599
        ):
            raise ValueError("http_status must be an integer between 100 and 599")
        if raw_payload is not None and not isinstance(raw_payload, bytes):
            raise TypeError("raw_payload must be exact response bytes or None")
        if result_state == "poll_error":
            if not error_code:
                raise ValueError("failed polls require an error_code")
            if http_status is None and raw_payload is not None:
                raise ValueError("transport failures without an HTTP response cannot have a payload")
        elif error_code is not None or http_status is None or not 200 <= http_status < 300 or not raw_payload:
            raise ValueError("successful observations require a 2xx status and non-empty raw payload")
        if canonical_fixture_id is not None and not canonical_fixture_id.strip():
            raise ValueError("canonical_fixture_id must be non-empty when supplied")
        if not isinstance(provenance, Mapping) or any(
            not isinstance(k, str) or not isinstance(v, str) or not k.strip()
            for k, v in provenance.items()
        ):
            raise ValueError("provenance must be a string-to-string mapping")
        allowed_headers = {
            "content-type", "date", "etag", "last-modified", "cache-control",
            "expires", "x-request-id", "x-provider-revision",
        }
        safe_headers: dict[str, str] = {}
        for name, value in (response_headers or {}).items():
            if not isinstance(name, str) or not isinstance(value, str):
                raise ValueError("response headers must be string pairs")
            normalized = name.strip().lower()
            if normalized not in allowed_headers:
                continue
            if "\r" in value or "\n" in value:
                raise ValueError("response header values must be single-line strings")
            safe_headers[normalized] = value
        headers_json = json.dumps(safe_headers, sort_keys=True, separators=(",", ":"))
        payload = raw_payload
        digest = hashlib.sha256(payload).hexdigest() if payload is not None else None
        identifier = poll_id or str(uuid.uuid4())
        try:
            uuid.UUID(identifier)
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("poll_id must be a UUID") from exc
        with self._connect() as db:
            db.execute(
                """INSERT INTO result_poll_attempts (
                    poll_id, schema_version, provider_id, provider_fixture_id,
                    canonical_fixture_id, request_started_at_utc,
                    response_received_at_utc, ledger_append_started_at_utc,
                    source_endpoint, http_status, raw_payload_sha256, raw_payload,
                    result_state, provenance_json, collection_kind, error_code,
                    transport_elapsed_ns, response_headers_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (identifier, _SCHEMA_VERSION, provider_id, provider_fixture_id,
                 canonical_fixture_id, started, received, append_started, source_endpoint,
                 http_status, digest, sqlite3.Binary(payload) if payload is not None else None,
                 result_state, json.dumps(dict(provenance), sort_keys=True, separators=(",", ":")),
                 collection_kind, error_code, transport_elapsed_ns, headers_json),
            )
        return identifier

    def append_capture_failure(
        self, *, provider_id: str, provider_fixture_id: str,
        canonical_fixture_id: str | None, request_started_at_utc: datetime,
        response_received_at_utc: datetime | None,
        ledger_append_started_at_utc: datetime | None,
        source_endpoint: str, http_status: int | None,
        raw_payload: bytes | None, response_headers: Mapping[str, str] | None,
        error_code: str, transport_elapsed_ns: int | None = None,
        poll_id: str | None = None,
    ) -> str:
        """Persist capture failure in the primary attempts table, never as a result."""
        return self.append(
            provider_id=provider_id, provider_fixture_id=provider_fixture_id,
            canonical_fixture_id=canonical_fixture_id,
            request_started_at_utc=request_started_at_utc,
            response_received_at_utc=response_received_at_utc,
            ledger_append_started_at_utc=ledger_append_started_at_utc,
            source_endpoint=source_endpoint, http_status=http_status,
            raw_payload=raw_payload, result_state="poll_error",
            provenance={"capture_failure": "true"}, error_code=error_code,
            poll_id=poll_id, transport_elapsed_ns=transport_elapsed_ns,
            response_headers=response_headers,
        )

    def capture_failures(self, provider_id: str, provider_fixture_id: str) -> tuple[dict, ...]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM result_poll_attempts
                   WHERE provider_id=? AND provider_fixture_id=?
                     AND error_code IN ('response_clock_unavailable', 'append_clock_unavailable')
                   ORDER BY rowid""",
                (provider_id, provider_fixture_id),
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def availability_interval(
        self, provider_id: str, provider_fixture_id: str
    ) -> ResultAvailabilityInterval:
        """Return the observed not-settled/completed bracket, never publication time."""
        with self._connect() as db:
            rows = db.execute(
                """SELECT response_received_at_utc, result_state
                   FROM result_poll_attempts
                   WHERE provider_id=? AND provider_fixture_id=?
                     AND collection_kind='prospective'
                   ORDER BY response_received_at_utc, ledger_append_started_at_utc, poll_id""",
                (provider_id, provider_fixture_id),
            ).fetchall()
        last_unsettled = None
        first_completed = None
        for row in rows:
            if row["result_state"] == "not_settled" and first_completed is None:
                last_unsettled = row["response_received_at_utc"]
            elif row["result_state"] == "completed" and first_completed is None:
                first_completed = row["response_received_at_utc"]
        seconds = None
        if last_unsettled and first_completed:
            before = datetime.fromisoformat(last_unsettled)
            after = datetime.fromisoformat(first_completed)
            seconds = max(0.0, (after - before).total_seconds())
        return ResultAvailabilityInterval(last_unsettled, first_completed, seconds)

    def attempts(self, provider_id: str, provider_fixture_id: str) -> tuple[dict, ...]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM result_poll_attempts
                   WHERE provider_id=? AND provider_fixture_id=?
                   ORDER BY response_received_at_utc, ledger_append_started_at_utc, poll_id""",
                (provider_id, provider_fixture_id),
            ).fetchall()
        return tuple(dict(row) for row in rows)


def execute_result_poll(
    ledger: ResultPollLedger, *, provider_id: str, provider_fixture_id: str,
    canonical_fixture_id: str | None, source_endpoint: str,
    transport: Callable[[], ResultPollResponse],
    clock: Callable[[], datetime],
    provenance: Mapping[str, str],
    poll_id: str | None = None,
    monotonic_clock: Callable[[], int] = time.monotonic_ns,
) -> str:
    """Capture UTC wall times and monotonic transport duration independently.

    Reuse poll_id only when retrying persistence of the same logical attempt.
    The append-start timestamp is sampled before SQLite append, not at durable
    commit. Wall-clock anomalies are retained as failed attempts, never outcomes.
    """
    started = clock()
    if not isinstance(started, datetime) or started.tzinfo is None or started.utcoffset() is None:
        raise ValueError("request clock must return timezone-aware timestamps")
    mono_start = monotonic_clock()
    if isinstance(mono_start, bool) or not isinstance(mono_start, int) or mono_start < 0:
        raise ValueError("monotonic clock must return a non-negative integer nanosecond value")

    try:
        response = transport()
    except Exception as exc:
        received = clock()
        append_started = clock()
        mono_end = monotonic_clock()
        elapsed = mono_end - mono_start if (
            isinstance(mono_end, int) and not isinstance(mono_end, bool) and mono_end >= mono_start
        ) else None
        ledger.append(
            provider_id=provider_id, provider_fixture_id=provider_fixture_id,
            canonical_fixture_id=canonical_fixture_id,
            request_started_at_utc=started, response_received_at_utc=received,
            ledger_append_started_at_utc=append_started, source_endpoint=source_endpoint,
            http_status=None, raw_payload=None, result_state="poll_error",
            provenance=provenance, error_code=type(exc).__name__, poll_id=poll_id,
            transport_elapsed_ns=elapsed,
        )
        raise

    received = clock()
    append_started = clock()
    mono_end = monotonic_clock()
    mono_valid = isinstance(mono_end, int) and not isinstance(mono_end, bool) and mono_end >= mono_start
    elapsed = mono_end - mono_start if mono_valid else None
    wall_valid = (
        isinstance(received, datetime) and received.tzinfo is not None and received.utcoffset() is not None
        and isinstance(append_started, datetime) and append_started.tzinfo is not None and append_started.utcoffset() is not None
        and started.astimezone(timezone.utc) <= received.astimezone(timezone.utc)
        <= append_started.astimezone(timezone.utc)
    )
    clock_error = None if mono_valid and wall_valid else (
        "monotonic_clock_anomaly" if not mono_valid else "wall_clock_order_anomaly"
    )

    def persist(status, payload, state, error=None):
        return ledger.append(
            provider_id=provider_id, provider_fixture_id=provider_fixture_id,
            canonical_fixture_id=canonical_fixture_id,
            request_started_at_utc=started, response_received_at_utc=received,
            ledger_append_started_at_utc=append_started, source_endpoint=source_endpoint,
            http_status=status, raw_payload=payload,
            result_state=state if error is None else "poll_error",
            provenance=provenance, error_code=error, poll_id=poll_id,
            transport_elapsed_ns=elapsed,
        )

    if not isinstance(response, ResultPollResponse):
        return persist(None, None, "poll_error", clock_error or "invalid_transport_response")
    status, payload, state = response.http_status, response.raw_payload, response.result_state
    valid_status = isinstance(status, int) and not isinstance(status, bool) and 100 <= status <= 599
    valid_payload = isinstance(payload, bytes)
    valid_state = isinstance(state, str) and state in _STATES
    if not valid_status or not valid_payload or not valid_state:
        return persist(
            status if valid_status else None,
            payload if valid_status and valid_payload else None,
            "poll_error", clock_error or "malformed_transport_response",
        )
    if not 200 <= status < 300:
        return persist(status, payload, "poll_error", clock_error or f"http_status_{status}")
    if not payload:
        return persist(status, payload, "poll_error", clock_error or "empty_success_payload")
    return persist(status, payload, state, clock_error)
