"""Append-only, source-attributed fixture and result observations."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any


@dataclass(frozen=True, slots=True)
class MatchObservation:
    observation_id: int
    source_id: str
    entity_type: str
    external_match_id: str
    observed_at_utc: datetime
    idempotency_key: str
    payload: dict[str, Any]
    payload_sha256: str


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("observed_at_utc must be timezone-aware")
    return value.astimezone(timezone.utc)


def _stamp(value: datetime) -> str:
    return _utc(value).isoformat(timespec="microseconds").replace("+00:00", "Z")


class MatchObservationStore:
    """Persist immutable fixture/result observations with exact-source history.

    Observations are never updated or deleted. Corrections are new observations
    with a later observed_at_utc and a new idempotency key.
    """

    ENTITY_TYPES = {"fixture", "result"}

    def __init__(self, database: str | Path, *, timeout_seconds: float = 10.0) -> None:
        self.database = str(database)
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(
            self.database, timeout=float(timeout_seconds), isolation_level=None,
            check_same_thread=False,
        )
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        if self.database != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
            self._db.execute("PRAGMA synchronous = FULL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS match_observations (
                observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id TEXT NOT NULL,
                entity_type TEXT NOT NULL CHECK (entity_type IN ('fixture', 'result')),
                external_match_id TEXT NOT NULL,
                observed_at_utc TEXT NOT NULL,
                idempotency_key TEXT NOT NULL UNIQUE,
                payload_json TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_observation_history
                ON match_observations(source_id, entity_type, external_match_id,
                                      observed_at_utc, observation_id);
            CREATE TRIGGER IF NOT EXISTS match_observations_no_update
                BEFORE UPDATE ON match_observations
                BEGIN SELECT RAISE(ABORT, 'match observations are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS match_observations_no_delete
                BEFORE DELETE ON match_observations
                BEGIN SELECT RAISE(ABORT, 'match observations are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self) -> "MatchObservationStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @staticmethod
    def _decode(row: sqlite3.Row) -> MatchObservation:
        return MatchObservation(
            observation_id=row["observation_id"],
            source_id=row["source_id"],
            entity_type=row["entity_type"],
            external_match_id=row["external_match_id"],
            observed_at_utc=datetime.fromisoformat(
                row["observed_at_utc"].replace("Z", "+00:00")
            ).astimezone(timezone.utc),
            idempotency_key=row["idempotency_key"],
            payload=json.loads(row["payload_json"]),
            payload_sha256=row["payload_sha256"],
        )

    def append(
        self,
        *,
        source_id: str,
        entity_type: str,
        external_match_id: str,
        observed_at_utc: datetime,
        idempotency_key: str,
        payload: dict[str, Any],
    ) -> MatchObservation:
        for name, value in (
            ("source_id", source_id),
            ("external_match_id", external_match_id),
            ("idempotency_key", idempotency_key),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if entity_type not in self.ENTITY_TYPES:
            raise ValueError("entity_type must be 'fixture' or 'result'")
        if not isinstance(payload, dict):
            raise ValueError("payload must be a JSON object")
        observed = _utc(observed_at_utc)
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.execute(
                    """INSERT OR IGNORE INTO match_observations
                    (source_id, entity_type, external_match_id, observed_at_utc,
                     idempotency_key, payload_json, payload_sha256)
                    VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (source_id.strip(), entity_type, external_match_id.strip(),
                     _stamp(observed), idempotency_key.strip(), encoded, digest),
                )
                row = self._db.execute(
                    "SELECT * FROM match_observations WHERE idempotency_key = ?",
                    (idempotency_key.strip(),),
                ).fetchone()
                identity = (
                    row["source_id"], row["entity_type"], row["external_match_id"],
                    row["observed_at_utc"], row["payload_sha256"],
                )
                expected = (
                    source_id.strip(), entity_type, external_match_id.strip(),
                    _stamp(observed), digest,
                )
                if identity != expected:
                    raise ValueError("idempotency_key already refers to a different observation")
                self._db.commit()
                return self._decode(row)
            except Exception:
                self._db.rollback()
                raise

    def history(
        self, source_id: str, entity_type: str, external_match_id: str
    ) -> tuple[MatchObservation, ...]:
        with self._lock:
            rows = self._db.execute(
                """SELECT * FROM match_observations
                WHERE source_id = ? AND entity_type = ? AND external_match_id = ?
                ORDER BY observed_at_utc, observation_id""",
                (source_id, entity_type, external_match_id),
            ).fetchall()
            return tuple(self._decode(row) for row in rows)

    def latest(
        self, source_id: str, entity_type: str, external_match_id: str
    ) -> MatchObservation | None:
        with self._lock:
            row = self._db.execute(
                """SELECT * FROM match_observations
                WHERE source_id = ? AND entity_type = ? AND external_match_id = ?
                ORDER BY observed_at_utc DESC, observation_id DESC LIMIT 1""",
                (source_id, entity_type, external_match_id),
            ).fetchone()
            return self._decode(row) if row else None
