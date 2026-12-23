"""Append-only store for pre-match fixture observations (without fabricated scores)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from omegaplus_engine.data.provider_authorization import ProviderAuthorization
from omegaplus_engine.sports.catalog import get_sport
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
    sport_id: str | None = None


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
                sport_id TEXT,
                kickoff_utc TEXT NOT NULL,
                competition TEXT NOT NULL,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                status TEXT NOT NULL,
                source TEXT NOT NULL,
                retrieved_at_utc TEXT NOT NULL,
                fingerprint TEXT NOT NULL UNIQUE,
                approval_reference TEXT,
                rights_review_reference TEXT,
                authorization_valid_from_utc TEXT,
                authorization_valid_until_utc TEXT,
                terms_version TEXT,
                reviewer_id TEXT,
                reviewed_at_utc TEXT,
                authorization_fingerprint TEXT,
                approved_competitions_json TEXT,
                permitted_purposes_json TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_fixture_observations_id
                ON fixture_observations(fixture_id, retrieved_at_utc);
            CREATE TRIGGER IF NOT EXISTS fixture_observations_no_update
                BEFORE UPDATE ON fixture_observations
                BEGIN SELECT RAISE(ABORT, 'fixture observations are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_observations_no_delete
                BEFORE DELETE ON fixture_observations
                BEGIN SELECT RAISE(ABORT, 'fixture observations are append-only'); END;
            CREATE TABLE IF NOT EXISTS fixture_ingestion_runs (
                run_id TEXT PRIMARY KEY,
                requested_date TEXT NOT NULL,
                timezone_name TEXT NOT NULL,
                started_at_utc TEXT NOT NULL,
                completed_at_utc TEXT NOT NULL,
                provider_fixtures_received INTEGER NOT NULL CHECK(provider_fixtures_received >= 0),
                observations_new INTEGER NOT NULL CHECK(observations_new >= 0),
                observations_reused INTEGER NOT NULL CHECK(observations_reused >= 0),
                quality_findings INTEGER NOT NULL CHECK(quality_findings >= 0),
                quota_json TEXT NOT NULL,
                report_json TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS fixture_ingestion_runs_no_update
                BEFORE UPDATE ON fixture_ingestion_runs
                BEGIN SELECT RAISE(ABORT, 'fixture ingestion runs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_ingestion_runs_no_delete
                BEFORE DELETE ON fixture_ingestion_runs
                BEGIN SELECT RAISE(ABORT, 'fixture ingestion runs are append-only'); END;
        """)
        columns = {row[1] for row in self._db.execute("PRAGMA table_info(fixture_observations)").fetchall()}
        if "sport_id" not in columns:
            self._db.execute("ALTER TABLE fixture_observations ADD COLUMN sport_id TEXT")
        for name in ("approval_reference", "rights_review_reference", "authorization_valid_from_utc", "authorization_valid_until_utc", "terms_version", "reviewer_id", "reviewed_at_utc", "authorization_fingerprint", "approved_competitions_json", "permitted_purposes_json"):
            if name not in columns:
                self._db.execute("ALTER TABLE fixture_observations ADD COLUMN " + name + " TEXT")
        self._db.execute(
            """CREATE INDEX IF NOT EXISTS idx_fixture_observations_sport_fixture
               ON fixture_observations(sport_id, fixture_id, retrieved_at_utc)"""
        )

    def record_observation(self, record: FixtureRecord, *, authorization: ProviderAuthorization | None = None, authorized_at_utc: datetime | None = None) -> dict[str, object]:
        if not isinstance(record, FixtureRecord):
            raise ValueError("record must be a FixtureRecord")
        fields = ("fixture_id", "competition", "home_team", "away_team", "status", "source")
        if not isinstance(record.sport_id, str) or not record.sport_id.strip():
            raise ValueError("sport_id is required for new fixture observations")
        get_sport(record.sport_id)
        payload = {"sport_id": record.sport_id.strip()}
        for field in fields:
            value = getattr(record, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty")
            payload[field] = value.strip()
        payload["kickoff_utc"] = _timestamp(record.kickoff_utc, "kickoff_utc")
        payload["retrieved_at_utc"] = _timestamp(record.retrieved_at_utc, "retrieved_at_utc")
        if authorization is not None:
            if not isinstance(authorization, ProviderAuthorization):
                raise PermissionError("provider rights authorization is required")
            authorized_at = datetime.now(timezone.utc) if authorized_at_utc is None else authorized_at_utc
            _timestamp(authorized_at, "authorized_at_utc")
            authorization.authorize(source_name=record.source, competition=record.competition, purpose="collection", at_utc=authorized_at)
            authorization.authorize(source_name=record.source, competition=record.competition, purpose="retention", at_utc=authorized_at)
            payload.update({
                "approval_reference": authorization.approval_reference,
                "rights_review_reference": authorization.rights_review_reference,
                "authorization_valid_from_utc": _timestamp(authorization.effective_from_utc, "effective_from_utc"),
                "authorization_valid_until_utc": _timestamp(authorization.effective_until_utc, "effective_until_utc"),
                "terms_version": authorization.terms_version,
                "reviewer_id": authorization.reviewer_id,
                "reviewed_at_utc": _timestamp(authorization.reviewed_at_utc, "reviewed_at_utc"),
                "authorization_fingerprint": authorization.authorization_fingerprint,
                "approved_competitions_json": json.dumps(sorted(authorization.approved_competitions), separators=(",", ":")),
                "permitted_purposes_json": json.dumps(sorted(authorization.permitted_purposes), separators=(",", ":")),
            })
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        fingerprint = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
        with self._lock:
            cur = self._db.execute(
                """INSERT OR IGNORE INTO fixture_observations
                (fixture_id,sport_id,kickoff_utc,competition,home_team,away_team,status,source,
                 retrieved_at_utc,fingerprint,approval_reference,rights_review_reference,
                 authorization_valid_from_utc,authorization_valid_until_utc,
                 terms_version,reviewer_id,reviewed_at_utc,authorization_fingerprint,
                 approved_competitions_json,permitted_purposes_json)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (payload["fixture_id"],payload["sport_id"],payload["kickoff_utc"],payload["competition"],
                 payload["home_team"],payload["away_team"],payload["status"],payload["source"],
                 payload["retrieved_at_utc"],fingerprint,payload.get("approval_reference"),
                 payload.get("rights_review_reference"),payload.get("authorization_valid_from_utc"),
                 payload.get("authorization_valid_until_utc"),payload.get("terms_version"),
                 payload.get("reviewer_id"),payload.get("reviewed_at_utc"),
                 payload.get("authorization_fingerprint"),payload.get("approved_competitions_json"),
                 payload.get("permitted_purposes_json")),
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

    def observations_for_fixture(self, fixture_id: str, *, sport_id: str | None = None) -> list[dict[str, object]]:
        """Return fixture observations; optionally restrict to an explicit sport.

        Omitting sport_id deliberately includes unresolved legacy rows so callers
        can inspect and audit them rather than silently losing historical data.
        """
        with self._lock:
            if sport_id is None:
                rows = self._db.execute(
                    "SELECT * FROM fixture_observations WHERE fixture_id=? ORDER BY retrieved_at_utc, observation_id",
                    (fixture_id,),
                ).fetchall()
            else:
                get_sport(sport_id)
                rows = self._db.execute(
                    "SELECT * FROM fixture_observations WHERE fixture_id=? AND sport_id=? ORDER BY retrieved_at_utc, observation_id",
                    (fixture_id, sport_id),
                ).fetchall()
        return [dict(row) for row in rows]

    def all_observations(self) -> list[dict[str, object]]:
        """Return a stable snapshot of all observations for read-only auditing."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM fixture_observations ORDER BY sport_id, fixture_id, retrieved_at_utc, observation_id"
            ).fetchall()
        return [dict(row) for row in rows]

    def quality_report(self, *, kickoff_tolerance_minutes: int = 5) -> dict[str, object]:
        """Audit the persisted snapshot without changing source observations."""
        from omegaplus_engine.data.fixture_quality import audit_fixture_observations

        return audit_fixture_observations(
            self.all_observations(),
            kickoff_tolerance_minutes=kickoff_tolerance_minutes,
        )

    def record_ingestion_run(self, run: dict[str, object]) -> dict[str, object]:
        """Append one immutable ingestion-run summary."""
        required = (
            "run_id", "requested_date", "timezone_name", "started_at_utc",
            "completed_at_utc", "provider_fixtures_received", "observations_new",
            "observations_reused", "quality_findings",
        )
        if not isinstance(run, dict) or any(key not in run for key in required):
            raise ValueError("run is missing required ingestion metadata")
        for key in ("provider_fixtures_received", "observations_new", "observations_reused", "quality_findings"):
            value = run[key]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{key} must be a non-negative integer")
        for key in ("run_id", "requested_date", "timezone_name", "started_at_utc", "completed_at_utc"):
            if not isinstance(run[key], str) or not run[key].strip():
                raise ValueError(f"{key} must be a non-empty string")
        quota = run.get("quota", {})
        report = run.get("report", {})
        if not isinstance(quota, dict) or not isinstance(report, dict):
            raise ValueError("quota and report must be objects")
        values = (
            run["run_id"], run["requested_date"], run["timezone_name"],
            run["started_at_utc"], run["completed_at_utc"],
            run["provider_fixtures_received"], run["observations_new"],
            run["observations_reused"], run["quality_findings"],
            json.dumps(quota, sort_keys=True), json.dumps(report, sort_keys=True),
        )
        with self._lock:
            self._db.execute(
                """INSERT INTO fixture_ingestion_runs
                (run_id,requested_date,timezone_name,started_at_utc,completed_at_utc,
                 provider_fixtures_received,observations_new,observations_reused,
                 quality_findings,quota_json,report_json)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                values,
            )
        return {"run_id": run["run_id"], "status": "recorded"}

    def ingestion_runs(self, *, limit: int = 100) -> list[dict[str, object]]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be a positive integer")
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM fixture_ingestion_runs ORDER BY completed_at_utc DESC, run_id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["quota"] = json.loads(item.pop("quota_json"))
            item["report"] = json.loads(item.pop("report_json"))
            result.append(item)
        return result

    def observation_count(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM fixture_observations").fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._db.close()
