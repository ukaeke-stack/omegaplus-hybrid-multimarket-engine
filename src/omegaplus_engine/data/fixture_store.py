"""Append-only store for pre-match fixture observations (without fabricated scores)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading


@dataclass(frozen=True, slots=True)
class FixtureRecord:
    fixture_id: str
    kickoff_utc: datetime
    competition: str
    home_team: str
    away_team: str
    status: str
    source: str
    retrieved_at_utc: datetime


def _timestamp(value: datetime, field: str) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class CanonicalFixtureStore:
    """Append-only SQLite observations for scheduled/live fixture metadata."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        if str(database) != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
        self._lock = threading.RLock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS fixture_observations (
                observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                fixture_id TEXT NOT NULL,
                kickoff_utc TEXT NOT NULL,
                competition TEXT NOT NULL,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                status TEXT NOT NULL,
                source TEXT NOT NULL,
                retrieved_at_utc TEXT NOT NULL,
                fingerprint TEXT NOT NULL UNIQUE
            );
            CREATE INDEX IF NOT EXISTS idx_fixture_observations_id
                ON fixture_observations(fixture_id, retrieved_at_utc);
            CREATE TRIGGER IF NOT EXISTS fixture_observations_no_update
                BEFORE UPDATE ON fixture_observations
                BEGIN SELECT RAISE(ABORT, 'fixture observations are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_observations_no_delete
                BEFORE DELETE ON fixture_observations
                BEGIN SELECT RAISE(ABORT, 'fixture observations are append-only'); END;
        """)

    def record_observation(self, record: FixtureRecord) -> dict[str, object]:
        if not isinstance(record, FixtureRecord):
            raise ValueError("record must be a FixtureRecord")
        fields = ("fixture_id", "competition", "home_team", "away_team", "status", "source")
        payload = {}
        for field in fields:
            value = getattr(record, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty")
            payload[field] = value.strip()
        payload["kickoff_utc"] = _timestamp(record.kickoff_utc, "kickoff_utc")
        payload["retrieved_at_utc"] = _timestamp(record.retrieved_at_utc, "retrieved_at_utc")
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        fingerprint = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
        with self._lock:
            cur = self._db.execute(
                """INSERT OR IGNORE INTO fixture_observations
                (fixture_id,kickoff_utc,competition,home_team,away_team,status,source,
                 retrieved_at_utc,fingerprint) VALUES (?,?,?,?,?,?,?,?,?)""",
                (payload["fixture_id"],payload["kickoff_utc"],payload["competition"],
                 payload["home_team"],payload["away_team"],payload["status"],payload["source"],
                 payload["retrieved_at_utc"],fingerprint),
            )
            row = self._db.execute(
                "SELECT observation_id FROM fixture_observations WHERE fingerprint=?",
                (fingerprint,),
            ).fetchone()
        return {
            "status": "observation_recorded" if cur.rowcount else "existing_observation_reused",
            "observation_id": row["observation_id"],
            "fingerprint": fingerprint,
        }

    def observations_for_fixture(self, fixture_id: str) -> list[dict[str, object]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM fixture_observations WHERE fixture_id=? ORDER BY retrieved_at_utc, observation_id",
                (fixture_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def all_observations(self) -> list[dict[str, object]]:
        """Return a stable snapshot of all observations for read-only auditing."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM fixture_observations ORDER BY fixture_id, retrieved_at_utc, observation_id"
            ).fetchall()
        return [dict(row) for row in rows]

    def quality_report(self, *, kickoff_tolerance_minutes: int = 5) -> dict[str, object]:
        """Audit the persisted snapshot without changing source observations."""
        from omegaplus_engine.data.fixture_quality import audit_fixture_observations

        return audit_fixture_observations(
            self.all_observations(),
            kickoff_tolerance_minutes=kickoff_tolerance_minutes,
        )

    def observation_count(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM fixture_observations").fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._db.close()
