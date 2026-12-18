"""Append-only, point-in-time observations for prospective provider capture.

This ledger records what this pipeline actually observed and when. It does not
infer historical availability from provider update timestamps or bulk archives.
Raw response bytes are retained exactly and identified by SHA-256.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import secrets
from contextlib import nullcontext
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse


_SCHEMA = """
CREATE TABLE IF NOT EXISTS provider_observations (
    observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_name TEXT NOT NULL,
    source_record_id TEXT NOT NULL,
    observed_at_utc TEXT NOT NULL,
    collector_version TEXT NOT NULL,
    source_endpoint TEXT NOT NULL,
    provider_revision TEXT,
    result_state TEXT,
    kickoff_at_utc TEXT,
    payload_sha256 TEXT NOT NULL,
    raw_payload BLOB NOT NULL,
    response_status INTEGER,
    response_headers_json TEXT NOT NULL DEFAULT '{}',
    approval_reference TEXT,
    rights_review_reference TEXT,
    authorization_valid_from_utc TEXT,
    authorization_valid_until_utc TEXT,
    UNIQUE (source_name, source_record_id, observed_at_utc, payload_sha256)
);
CREATE INDEX IF NOT EXISTS idx_observation_record_time
    ON provider_observations(source_name, source_record_id, observed_at_utc);
CREATE TABLE IF NOT EXISTS observation_processing (
    observation_id INTEGER PRIMARY KEY REFERENCES provider_observations(observation_id),
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','processed')),
    contract_id TEXT,
    lease_token TEXT,
    lease_owner TEXT,
    lease_expires_at_utc TEXT,
    updated_at_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS observation_processing_lease_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    observation_id INTEGER NOT NULL,
    event_type TEXT NOT NULL CHECK(event_type IN ('claimed','reclaimed','completed')),
    worker_id TEXT NOT NULL,
    lease_expires_at_utc TEXT,
    event_at_utc TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS observation_processing_lease_events_no_update
BEFORE UPDATE ON observation_processing_lease_events BEGIN
    SELECT RAISE(ABORT, 'processing lease events are append-only');
END;
CREATE TRIGGER IF NOT EXISTS observation_processing_lease_events_no_delete
BEFORE DELETE ON observation_processing_lease_events BEGIN
    SELECT RAISE(ABORT, 'processing lease events are append-only');
END;
CREATE TABLE IF NOT EXISTS observation_processing_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    observation_id INTEGER NOT NULL,
    event_type TEXT NOT NULL CHECK(event_type IN ('queued','processed')),
    contract_id TEXT,
    event_at_utc TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS observation_processing_events_no_update
BEFORE UPDATE ON observation_processing_events BEGIN
    SELECT RAISE(ABORT, 'processing events are append-only');
END;
CREATE TRIGGER IF NOT EXISTS observation_processing_events_no_delete
BEFORE DELETE ON observation_processing_events BEGIN
    SELECT RAISE(ABORT, 'processing events are append-only');
END;
CREATE TABLE IF NOT EXISTS observation_processing_failure_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    observation_id INTEGER NOT NULL,
    worker_id TEXT NOT NULL,
    failure_code TEXT NOT NULL CHECK(failure_code GLOB '[A-Z0-9_]*'),
    event_at_utc TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS observation_processing_failure_events_no_update
BEFORE UPDATE ON observation_processing_failure_events BEGIN
    SELECT RAISE(ABORT, 'processing failure events are append-only');
END;
CREATE TRIGGER IF NOT EXISTS observation_processing_failure_events_validate_insert
BEFORE INSERT ON observation_processing_failure_events
WHEN length(NEW.failure_code) < 1
  OR length(NEW.failure_code) > 64
  OR NEW.failure_code GLOB '*[^A-Z0-9_]*'
BEGIN
    SELECT RAISE(ABORT, 'failure_code must be a short uppercase identifier');
END;
CREATE TRIGGER IF NOT EXISTS observation_processing_failure_events_no_delete
BEFORE DELETE ON observation_processing_failure_events BEGIN
    SELECT RAISE(ABORT, 'processing failure events are append-only');
END;

CREATE TRIGGER IF NOT EXISTS provider_observations_no_update
BEFORE UPDATE ON provider_observations
BEGIN
    SELECT RAISE(ABORT, 'provider observations are append-only');
END;
CREATE TRIGGER IF NOT EXISTS provider_observations_no_delete
BEFORE DELETE ON provider_observations
BEGIN
    SELECT RAISE(ABORT, 'provider observations are append-only');
END;
"""


def _utc_iso(value: datetime, field: str) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat()


def _https_endpoint(value: str) -> None:
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("source_endpoint must be an HTTPS URL")


class ObservationLedger:
    """SQLite ledger preserving every distinct observed provider payload."""

    def __init__(self, database: str | Path):
        self.database = str(database)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)
            # Schema inspection and ALTER TABLE must share one write lock.
            # Otherwise simultaneous first-start workers can both observe a
            # missing column and race the same migration.
            connection.execute("BEGIN IMMEDIATE")
            try:
                columns = {
                    row["name"]
                    for row in connection.execute(
                        "PRAGMA table_info(provider_observations)"
                    )
                }
                processing_columns = {
                    row["name"]
                    for row in connection.execute(
                        "PRAGMA table_info(observation_processing)"
                    )
                }
                for column in ("lease_token", "lease_owner", "lease_expires_at_utc"):
                    if column not in processing_columns:
                        connection.execute(
                            f"ALTER TABLE observation_processing ADD COLUMN {column} TEXT"
                        )
                if "response_status" not in columns:
                    connection.execute(
                        "ALTER TABLE provider_observations ADD COLUMN response_status INTEGER"
                    )
                if "response_headers_json" not in columns:
                    connection.execute(
                        "ALTER TABLE provider_observations "
                        "ADD COLUMN response_headers_json TEXT NOT NULL DEFAULT '{}'"
                    )
                for column in (
                    "approval_reference",
                    "rights_review_reference",
                    "authorization_valid_from_utc",
                    "authorization_valid_until_utc",
                ):
                    if column not in columns:
                        connection.execute(
                            f"ALTER TABLE provider_observations ADD COLUMN {column} TEXT"
                        )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database, timeout=30)
        connection.row_factory = sqlite3.Row
        return connection

    def append_observation(
        self,
        *,
        source_name: str,
        source_record_id: str,
        observed_at_utc: datetime,
        collector_version: str,
        source_endpoint: str,
        raw_payload: bytes | str,
        provider_revision: str | None = None,
        result_state: str | None = None,
        kickoff_at_utc: datetime | None = None,
        response_status: int | None = None,
        response_headers: Mapping[str, str] | None = None,
        approval_reference: str | None = None,
        rights_review_reference: str | None = None,
        authorization_valid_from_utc: datetime | None = None,
        authorization_valid_until_utc: datetime | None = None,
        _connection: sqlite3.Connection | None = None,
    ) -> int:
        """Append a captured response; identical retries are idempotent."""
        for value, field in (
            (source_name, "source_name"),
            (source_record_id, "source_record_id"),
            (collector_version, "collector_version"),
        ):
            if not value.strip():
                raise ValueError(f"{field} cannot be empty")
        _https_endpoint(source_endpoint)
        observed = _utc_iso(observed_at_utc, "observed_at_utc")
        kickoff = (
            _utc_iso(kickoff_at_utc, "kickoff_at_utc")
            if kickoff_at_utc is not None
            else None
        )
        payload = raw_payload.encode("utf-8") if isinstance(raw_payload, str) else bytes(raw_payload)
        if not payload:
            raise ValueError("raw_payload cannot be empty")
        digest = hashlib.sha256(payload).hexdigest()
        if response_status is not None and not 100 <= response_status <= 599:
            raise ValueError("response_status must be an HTTP status from 100 to 599")
        allowed_headers = {
            "content-type", "date", "etag", "last-modified", "cache-control",
            "expires", "x-request-id", "x-provider-revision",
        }
        safe_headers: dict[str, str] = {}
        for name, value in (response_headers or {}).items():
            normalized = name.strip().lower()
            if normalized not in allowed_headers:
                continue
            if not isinstance(value, str) or "\r" in value or "\n" in value:
                raise ValueError("response header values must be single-line strings")
            safe_headers[normalized] = value
        headers_json = json.dumps(safe_headers, sort_keys=True, separators=(",", ":"))

        provenance_values = (
            approval_reference, rights_review_reference,
            authorization_valid_from_utc, authorization_valid_until_utc,
        )
        if any(value is not None for value in provenance_values):
            if not approval_reference or not approval_reference.strip():
                raise ValueError("approval_reference is required with authorization provenance")
            if not rights_review_reference or not rights_review_reference.strip():
                raise ValueError("rights_review_reference is required with authorization provenance")
            if authorization_valid_from_utc is None or authorization_valid_until_utc is None:
                raise ValueError("authorization validity bounds are required with authorization provenance")
        valid_from = (
            _utc_iso(authorization_valid_from_utc, "authorization_valid_from_utc")
            if authorization_valid_from_utc is not None else None
        )
        valid_until = (
            _utc_iso(authorization_valid_until_utc, "authorization_valid_until_utc")
            if authorization_valid_until_utc is not None else None
        )
        if valid_from is not None and valid_until is not None and valid_until <= valid_from:
            raise ValueError("authorization_valid_until_utc must be later than authorization_valid_from_utc")

        connection_context = nullcontext(_connection) if _connection is not None else self._connect()
        with connection_context as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO provider_observations (
                    source_name, source_record_id, observed_at_utc,
                    collector_version, source_endpoint, provider_revision,
                    result_state, kickoff_at_utc, payload_sha256, raw_payload,
                    response_status, response_headers_json, approval_reference,
                    rights_review_reference, authorization_valid_from_utc,
                    authorization_valid_until_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source_name, source_record_id, observed, collector_version,
                    source_endpoint, provider_revision, result_state, kickoff,
                    digest, sqlite3.Binary(payload), response_status, headers_json,
                    approval_reference, rights_review_reference, valid_from, valid_until,
                ),
            )
            row = connection.execute(
                """
                SELECT observation_id, approval_reference, rights_review_reference,
                       authorization_valid_from_utc, authorization_valid_until_utc
                FROM provider_observations
                WHERE source_name = ? AND source_record_id = ?
                  AND observed_at_utc = ? AND payload_sha256 = ?
                """,
                (source_name, source_record_id, observed, digest),
            ).fetchone()
            inserted = connection.execute(
                "INSERT OR IGNORE INTO observation_processing "
                "(observation_id, status, updated_at_utc) VALUES (?, 'pending', ?)",
                (row["observation_id"], datetime.now(timezone.utc).isoformat()),
            ).rowcount
            if inserted:
                connection.execute(
                    "INSERT INTO observation_processing_events "
                    "(observation_id, event_type, event_at_utc) VALUES (?, 'queued', ?)",
                    (row["observation_id"], datetime.now(timezone.utc).isoformat()),
                )
            expected_provenance = (approval_reference, rights_review_reference, valid_from, valid_until)
            stored_provenance = (
                row["approval_reference"], row["rights_review_reference"],
                row["authorization_valid_from_utc"], row["authorization_valid_until_utc"],
            )
            if stored_provenance != expected_provenance:
                raise ValueError(
                    "idempotent observation retry conflicts with stored authorization provenance"
                )
        return int(row["observation_id"])


    def append_observations_batch(self, observations: Sequence[Mapping]) -> tuple[int, ...]:
        """Append a related observation batch atomically in one SQLite transaction.

        Every item uses the same validation and idempotency rules as
        append_observation. Any invalid row or conflicting retry rolls back
        the entire batch, so callers never observe a partial response batch.
        """
        if not observations:
            raise ValueError("observation batch cannot be empty")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return tuple(
                self.append_observation(**dict(item), _connection=connection)
                for item in observations
            )


    def claim_pending_processing(
        self, *, worker_id: str, now_utc: datetime, lease_seconds: int = 120,
        limit: int = 100,
    ) -> tuple[dict, ...]:
        """Atomically lease pending observations; expired leases may be reclaimed."""
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("worker_id cannot be empty")
        now = _utc_iso(now_utc, "now_utc")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds < 1:
            raise ValueError("lease_seconds must be a positive integer")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be a positive integer")
        expires = (datetime.fromisoformat(now) + timedelta(seconds=lease_seconds)).isoformat()
        claimed = []
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                """SELECT observation_id FROM observation_processing
                   WHERE status='pending'
                     AND (lease_token IS NULL OR lease_expires_at_utc <= ?)
                   ORDER BY observation_id LIMIT ?""", (now, limit)
            ).fetchall()
            for row in rows:
                observation_id = int(row["observation_id"])
                previous = connection.execute(
                    "SELECT lease_token FROM observation_processing WHERE observation_id=?",
                    (observation_id,),
                ).fetchone()["lease_token"]
                token = secrets.token_urlsafe(32)
                cursor = connection.execute(
                    """UPDATE observation_processing
                       SET lease_token=?, lease_owner=?, lease_expires_at_utc=?, updated_at_utc=?
                       WHERE observation_id=? AND status='pending'
                         AND (lease_token IS NULL OR lease_expires_at_utc <= ?)""",
                    (token, worker_id, expires, now, observation_id, now),
                )
                if cursor.rowcount == 1:
                    connection.execute(
                        """INSERT INTO observation_processing_lease_events
                           (observation_id,event_type,worker_id,lease_expires_at_utc,event_at_utc)
                           VALUES(?,?,?,?,?)""",
                        (observation_id, "reclaimed" if previous else "claimed", worker_id, expires, now),
                    )
                    claimed.append(observation_id)
            if claimed:
                placeholders = ",".join("?" for _ in claimed)
                rows = connection.execute(
                    f"""SELECT o.observation_id,o.source_name,o.source_record_id,
                               o.observed_at_utc,o.payload_sha256,o.raw_payload,
                               o.collector_version,o.source_endpoint,o.provider_revision,
                               o.approval_reference,o.rights_review_reference,
                               o.authorization_valid_from_utc,o.authorization_valid_until_utc,
                               o.response_status,o.response_headers_json,
                               p.lease_token,p.lease_owner,p.lease_expires_at_utc
                        FROM provider_observations o JOIN observation_processing p USING(observation_id)
                        WHERE o.observation_id IN ({placeholders}) ORDER BY o.observation_id""",
                    tuple(claimed),
                ).fetchall()
                return tuple(dict(row) for row in rows)
        return ()

    def complete_processing_claim(
        self, observation_id: int, contract_id: str, *, lease_token: str,
        processed_at_utc: datetime,
    ) -> bool:
        """Complete only the current lease; stale workers cannot acknowledge."""
        if not isinstance(lease_token, str) or not lease_token:
            raise ValueError("lease_token is required")
        processed_at = _utc_iso(processed_at_utc, "processed_at_utc")
        if not isinstance(contract_id, str) or not contract_id.strip():
            raise ValueError("contract_id cannot be empty")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT status,contract_id,lease_owner,lease_expires_at_utc FROM observation_processing
                   WHERE observation_id=? AND lease_token=?""",
                (observation_id, lease_token),
            ).fetchone()
            if (row is None or row["status"] != "pending"
                    or row["lease_expires_at_utc"] is None
                    or row["lease_expires_at_utc"] <= processed_at):
                return False
            connection.execute(
                """UPDATE observation_processing
                   SET status='processed',contract_id=?,lease_token=NULL,lease_owner=NULL,
                       lease_expires_at_utc=NULL,updated_at_utc=?
                   WHERE observation_id=? AND lease_token=? AND status='pending'""",
                (contract_id, processed_at, observation_id, lease_token),
            )
            connection.execute(
                """INSERT INTO observation_processing_events
                   (observation_id,event_type,contract_id,event_at_utc)
                   VALUES(?,'processed',?,?)""",
                (observation_id, contract_id, processed_at),
            )
            connection.execute(
                """INSERT INTO observation_processing_lease_events
                   (observation_id,event_type,worker_id,event_at_utc)
                   VALUES(?,'completed',?,?)""",
                (observation_id, row["lease_owner"], processed_at),
            )
            return True

    def record_processing_failure(
        self, observation_id: int, *, worker_id: str,
        failure_code: str, failed_at_utc: datetime,
    ) -> None:
        """Persist a sanitized, append-only processing failure event."""
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("worker_id cannot be empty")
        if not isinstance(failure_code, str) or not failure_code:
            raise ValueError("failure_code cannot be empty")
        if len(failure_code) > 64 or not all(
            char.isupper() or char.isdigit() or char == "_"
            for char in failure_code
        ):
            raise ValueError("failure_code must be a short uppercase identifier")
        occurred = _utc_iso(failed_at_utc, "failed_at_utc")
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO observation_processing_failure_events
                   (observation_id,worker_id,failure_code,event_at_utc)
                   VALUES(?,?,?,?)""",
                (observation_id, worker_id, failure_code, occurred),
            )

    def processing_failure_events(self, observation_id: int) -> tuple[dict, ...]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT event_id,observation_id,worker_id,failure_code,event_at_utc
                   FROM observation_processing_failure_events
                   WHERE observation_id=? ORDER BY event_id""",
                (observation_id,),
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def processing_lease_events(self, observation_id: int) -> tuple[dict, ...]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM observation_processing_lease_events WHERE observation_id=? ORDER BY event_id",
                (observation_id,),
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def pending_processing(self, *, limit: int = 500) -> tuple[dict, ...]:
        """Return durable observations awaiting downstream processing."""
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be a positive integer")
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT o.observation_id, o.source_name, o.source_record_id,
                          o.observed_at_utc, o.payload_sha256, p.status
                   FROM observation_processing AS p
                   JOIN provider_observations AS o USING(observation_id)
                   WHERE p.status='pending'
                   ORDER BY o.observation_id LIMIT ?""",
                (limit,),
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def mark_observation_processed(
        self, observation_id: int, contract_id: str, *, lease_token: str,
        processed_at_utc: datetime,
    ) -> bool:
        """Compatibility name for lease-fenced acknowledgement."""
        return self.complete_processing_claim(
            observation_id, contract_id, lease_token=lease_token,
            processed_at_utc=processed_at_utc,
        )

    def processing_events(self, observation_id: int) -> tuple[dict, ...]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM observation_processing_events WHERE observation_id=? ORDER BY event_id",
                (observation_id,),
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def observations_as_of(
        self, cutoff_utc: datetime, *, source_name: str | None = None
    ) -> list[dict]:
        """Return captured events no later than cutoff, in observation order."""
        cutoff = _utc_iso(cutoff_utc, "cutoff_utc")
        query = "SELECT * FROM provider_observations WHERE observed_at_utc <= ?"
        parameters: list[str] = [cutoff]
        if source_name is not None:
            query += " AND source_name = ?"
            parameters.append(source_name)
        query += " ORDER BY observed_at_utc, observation_id"
        with self._connect() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [dict(row) for row in rows]

    def latest_by_record_as_of(self, cutoff_utc: datetime) -> list[dict]:
        """Return the last captured version of each source record at a cutoff."""
        cutoff = _utc_iso(cutoff_utc, "cutoff_utc")
        query = """
            WITH latest_time AS (
                SELECT source_name, source_record_id,
                       MAX(observed_at_utc) AS latest_observed_at
                FROM provider_observations
                WHERE observed_at_utc <= ?
                GROUP BY source_name, source_record_id
            ),
            latest_event AS (
                SELECT observation.source_name, observation.source_record_id,
                       MAX(observation.observation_id) AS latest_observation_id
                FROM provider_observations AS observation
                JOIN latest_time AS latest
                  ON observation.source_name = latest.source_name
                 AND observation.source_record_id = latest.source_record_id
                 AND observation.observed_at_utc = latest.latest_observed_at
                GROUP BY observation.source_name, observation.source_record_id
            )
            SELECT observation.* FROM provider_observations AS observation
            JOIN latest_event AS latest
              ON observation.observation_id = latest.latest_observation_id
            ORDER BY observation.source_name, observation.source_record_id
        """
        with self._connect() as connection:
            rows = connection.execute(query, (cutoff,)).fetchall()
        return [dict(row) for row in rows]



@dataclass(frozen=True, slots=True)
class ObservationProcessingResult:
    """Sanitized outcome of one bounded pending-observation recovery pass."""

    claimed: int
    processed: int
    failed: int
    lease_lost: int
    observation_ids: tuple[int, ...]


def process_pending_observations(
    ledger: ObservationLedger,
    processor: Callable[[Mapping], str],
    *,
    worker_id: str,
    now_utc: datetime,
    lease_seconds: int = 120,
    limit: int = 100,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> ObservationProcessingResult:
    """Replay exact captured observations through an idempotent processor.

    The processor must durably persist the canonical contract and any
    idempotent downstream enqueue before returning its stable contract ID.
    Ledger acknowledgement is a separate transaction: a crash between those
    writes causes safe at-least-once replay, not an exactly-once guarantee.
    Exceptions are reduced to class names; the claim remains pending until
    its lease expires and can be reclaimed by a later worker.
    """
    if not isinstance(ledger, ObservationLedger):
        raise TypeError("ledger must be an ObservationLedger")
    if not callable(processor):
        raise TypeError("processor must be callable")
    if not callable(clock):
        raise ValueError("clock must be callable")
    _utc_iso(now_utc, "now_utc")
    claimed = ledger.claim_pending_processing(
        worker_id=worker_id, now_utc=now_utc,
        lease_seconds=lease_seconds, limit=limit,
    )
    processed = failed = lease_lost = 0
    observation_ids: list[int] = []
    for observation in claimed:
        observation_id = int(observation["observation_id"])
        observation_ids.append(observation_id)
        try:
            contract_id = processor(observation)
            if not isinstance(contract_id, str) or not contract_id.strip():
                raise ValueError("processor must return a stable contract ID")
        except Exception:
            failed += 1
            failure_at = clock()
            ledger.record_processing_failure(
                observation_id,
                worker_id=worker_id,
                failure_code="PROCESSOR_FAILURE",
                failed_at_utc=failure_at,
            )
            continue
        completed_at = clock()
        _utc_iso(completed_at, "clock timestamp")
        acknowledged = ledger.complete_processing_claim(
            observation_id, contract_id,
            lease_token=observation["lease_token"],
            processed_at_utc=completed_at,
        )
        if acknowledged:
            processed += 1
        else:
            lease_lost += 1
    return ObservationProcessingResult(
        claimed=len(claimed), processed=processed, failed=failed,
        lease_lost=lease_lost, observation_ids=tuple(observation_ids),
    )
