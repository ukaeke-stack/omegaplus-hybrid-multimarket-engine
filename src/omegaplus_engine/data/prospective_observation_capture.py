"""Provider-neutral, append-only storage for prospective result observations.

This capture store is deliberately disconnected from the strict result-availability
resolver and all MODEL-11 benchmark/training paths. It stores observations, not
claims about first public publication time. No provider client or credential access
is implemented here.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import Any, Mapping


OBSERVATION_SCHEMA_VERSION = "prospective-result-observation-v1"
CLASSIFICATIONS = {
    "provider_update", "collector_first_seen", "confirmed_result_observation",
    "correction", "coverage_gap", "historical_snapshot", "ambiguous",
}


def _utc(value: datetime | None, field: str, *, required: bool = False) -> str | None:
    if value is None:
        if required:
            raise ValueError(f"{field} is required")
        return None
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _json_object(value: Mapping[str, Any], field: str) -> str:
    if not isinstance(value, Mapping):
        raise ValueError(f"{field} must be a mapping")
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must contain JSON-serializable values") from exc


@dataclass(frozen=True, slots=True)
class ProspectiveObservation:
    observation_id: str
    provider: str
    provider_event_id: str
    raw_payload: bytes
    collector_received_at_utc: datetime
    collector_persisted_at_utc: datetime
    classification: str
    endpoint_or_channel: str
    response_status: str
    provider_event_time: datetime | None = None
    retrieved_at_utc: datetime | None = None
    canonical_match_id: str | None = None
    identity_adjudication_ref: str | None = None
    raw_status: str | None = None
    raw_score: Mapping[str, Any] | None = None
    cursor_or_sequence: str | None = None
    parser_version: str = "unparsed"
    source_schema_version: str = "unknown"
    coverage_mode: str = "unknown"
    licence_status: str = "unreviewed"
    licence_reference: str | None = None
    previous_observation_id: str | None = None
    metadata: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        for field in ("observation_id", "provider", "provider_event_id",
                      "endpoint_or_channel", "response_status", "parser_version",
                      "source_schema_version", "coverage_mode", "licence_status"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        if not isinstance(self.raw_payload, bytes) or not self.raw_payload:
            raise ValueError("raw_payload must be non-empty bytes")
        if self.classification not in CLASSIFICATIONS:
            raise ValueError("unsupported observation classification")
        _utc(self.collector_received_at_utc, "collector_received_at_utc", required=True)
        _utc(self.collector_persisted_at_utc, "collector_persisted_at_utc", required=True)
        received_dt = self.collector_received_at_utc.astimezone(timezone.utc)
        persisted_dt = self.collector_persisted_at_utc.astimezone(timezone.utc)
        if persisted_dt < received_dt:
            raise ValueError("collector_persisted_at_utc cannot precede collector_received_at_utc")
        _utc(self.provider_event_time, "provider_event_time")
        _utc(self.retrieved_at_utc, "retrieved_at_utc")
        if self.raw_score is not None:
            _json_object(self.raw_score, "raw_score")
        if self.metadata is not None:
            _json_object(self.metadata, "metadata")
        for field in ("canonical_match_id", "identity_adjudication_ref", "raw_status",
                      "cursor_or_sequence", "licence_reference", "previous_observation_id"):
            value = getattr(self, field)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{field} must be a non-empty string when provided")


class ProspectiveObservationStore:
    """Content-addressed raw payload store plus SQLite append-only observation index."""

    def __init__(self, database: str | Path, artifact_directory: str | Path):
        self.database = Path(database)
        self.artifact_directory = Path(artifact_directory)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.artifact_directory.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS capture_observations (
                    observation_id TEXT PRIMARY KEY,
                    schema_version TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    provider_event_id TEXT NOT NULL,
                    canonical_match_id TEXT,
                    identity_adjudication_ref TEXT,
                    provider_event_time TEXT,
                    collector_received_at_utc TEXT NOT NULL,
                    collector_persisted_at_utc TEXT NOT NULL,
                    retrieved_at_utc TEXT,
                    raw_status TEXT,
                    raw_score_json TEXT,
                    endpoint_or_channel TEXT NOT NULL,
                    cursor_or_sequence TEXT,
                    response_status TEXT NOT NULL,
                    raw_payload_ref TEXT NOT NULL,
                    raw_payload_bytes INTEGER NOT NULL,
                    raw_sha256 TEXT NOT NULL,
                    parser_version TEXT NOT NULL,
                    source_schema_version TEXT NOT NULL,
                    coverage_mode TEXT NOT NULL,
                    licence_status TEXT NOT NULL,
                    licence_reference TEXT,
                    classification TEXT NOT NULL,
                    previous_observation_id TEXT,
                    metadata_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS capture_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    event_at_utc TEXT NOT NULL,
                    details_json TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS observations_no_update
                BEFORE UPDATE ON capture_observations
                BEGIN SELECT RAISE(ABORT, 'capture observations are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS observations_no_delete
                BEFORE DELETE ON capture_observations
                BEGIN SELECT RAISE(ABORT, 'capture observations are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS events_no_update
                BEFORE UPDATE ON capture_events
                BEGIN SELECT RAISE(ABORT, 'capture events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS events_no_delete
                BEFORE DELETE ON capture_events
                BEGIN SELECT RAISE(ABORT, 'capture events are append-only'); END;
            """)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database, timeout=30)
        connection.row_factory = sqlite3.Row
        return connection

    def _persist_payload(self, payload: bytes) -> tuple[str, str]:
        digest = hashlib.sha256(payload).hexdigest()
        destination = self.artifact_directory / digest[:2] / digest
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            existing = destination.read_bytes()
            if hashlib.sha256(existing).hexdigest() != digest or existing != payload:
                raise ValueError("content-addressed artifact collision or corruption")
            return str(destination), digest
        fd, temporary_name = tempfile.mkstemp(prefix=".capture-", dir=destination.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary_name, destination)
            except FileExistsError:
                if destination.read_bytes() != payload:
                    raise ValueError("content-addressed artifact collision or corruption")
            finally:
                os.unlink(temporary_name)
        except Exception:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)
            raise
        return str(destination), digest

    def append(self, observation: ProspectiveObservation) -> dict[str, Any]:
        """Persist raw bytes first, then append immutable metadata; never resolves eligibility."""
        if not isinstance(observation, ProspectiveObservation):
            raise ValueError("observation must be a ProspectiveObservation")
        artifact_ref, digest = self._persist_payload(observation.raw_payload)
        row = {
            "observation_id": observation.observation_id,
            "schema_version": OBSERVATION_SCHEMA_VERSION,
            "provider": observation.provider,
            "provider_event_id": observation.provider_event_id,
            "canonical_match_id": observation.canonical_match_id,
            "identity_adjudication_ref": observation.identity_adjudication_ref,
            "provider_event_time": _utc(observation.provider_event_time, "provider_event_time"),
            "collector_received_at_utc": _utc(observation.collector_received_at_utc, "collector_received_at_utc", required=True),
            "collector_persisted_at_utc": _utc(observation.collector_persisted_at_utc, "collector_persisted_at_utc", required=True),
            "retrieved_at_utc": _utc(observation.retrieved_at_utc, "retrieved_at_utc"),
            "raw_status": observation.raw_status,
            "raw_score_json": _json_object(observation.raw_score, "raw_score") if observation.raw_score is not None else None,
            "endpoint_or_channel": observation.endpoint_or_channel,
            "cursor_or_sequence": observation.cursor_or_sequence,
            "response_status": observation.response_status,
            "raw_payload_ref": artifact_ref,
            "raw_payload_bytes": len(observation.raw_payload),
            "raw_sha256": digest,
            "parser_version": observation.parser_version,
            "source_schema_version": observation.source_schema_version,
            "coverage_mode": observation.coverage_mode,
            "licence_status": observation.licence_status,
            "licence_reference": observation.licence_reference,
            "classification": observation.classification,
            "previous_observation_id": observation.previous_observation_id,
            "metadata_json": _json_object(observation.metadata or {}, "metadata"),
        }
        columns = tuple(row)
        placeholders = ", ".join("?" for _ in columns)
        with self._connect() as connection:
            try:
                connection.execute(
                    f"INSERT INTO capture_observations ({', '.join(columns)}) VALUES ({placeholders})",
                    tuple(row[column] for column in columns),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"observation_id already exists: {observation.observation_id}") from exc
        return {**row, "raw_payload": None}

    def record_coverage_event(
        self, event_type: str, event_at_utc: datetime, details: Mapping[str, Any]
    ) -> int:
        """Append an outage, empty poll, reconnect, pagination failure or other gap event."""
        if not isinstance(event_type, str) or not event_type.strip():
            raise ValueError("event_type must be a non-empty string")
        timestamp = _utc(event_at_utc, "event_at_utc", required=True)
        payload = _json_object(details, "details")
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO capture_events (event_type, event_at_utc, details_json) VALUES (?, ?, ?)",
                (event_type, timestamp, payload),
            )
            return int(cursor.lastrowid)

    def observations(self) -> list[dict[str, Any]]:
        """Return capture metadata only; this method is not wired to the benchmark."""
        with self._connect() as connection:
            return [dict(row) for row in connection.execute(
                "SELECT * FROM capture_observations ORDER BY collector_persisted_at_utc, observation_id"
            )]

    def coverage_events(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            return [dict(row) for row in connection.execute(
                "SELECT * FROM capture_events ORDER BY event_id"
            )]
