"""Append-only SQLite store for canonical match observations.

The store preserves source-level observations rather than silently overwriting a
match result when a provider later corrects it. It does not decide which source
is authoritative; reconciliation belongs to the verification layer.
"""
from __future__ import annotations

from datetime import timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.provider_authorization import ProviderAuthorization
from omegaplus_engine.sports.catalog import SPORTS


def _utc_iso(value, name: str) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _payload(record: MatchRecord) -> dict[str, object]:
    if not isinstance(record, MatchRecord):
        raise ValueError("record must be a canonical MatchRecord")
    for name in ("match_id", "competition", "home_team", "away_team", "source"):
        value = getattr(record, name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be non-empty")
    for name in ("home_goals", "away_goals"):
        value = getattr(record, name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    kickoff = _utc_iso(record.kickoff_utc, "kickoff_utc")
    retrieved = _utc_iso(record.retrieved_at_utc, "retrieved_at_utc")
    if retrieved < kickoff:
        raise ValueError("retrieved_at_utc cannot precede kickoff_utc")
    sport_id = record.sport_id
    if sport_id is not None:
        if not isinstance(sport_id, str) or not sport_id.strip():
            raise ValueError("sport_id must be a registered non-empty identifier")
        try:
            SPORTS.get(sport_id.strip())
        except KeyError as exc:
            raise ValueError(f"unknown sport_id: {sport_id!r}") from exc
    payload = {
        "match_id": record.match_id.strip(),
        "kickoff_utc": kickoff,
        "competition": record.competition.strip(),
        "home_team": record.home_team.strip(),
        "away_team": record.away_team.strip(),
        "home_goals": record.home_goals,
        "away_goals": record.away_goals,
        "source": record.source.strip(),
        "retrieved_at_utc": retrieved,
    }
    if sport_id is not None:
        payload["sport_id"] = sport_id.strip()
    return payload


def _fingerprint(payload: dict[str, object]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class CanonicalMatchStore:
    """Thread-safe append-only observations backed by SQLite."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._connection = sqlite3.connect(
            str(database), check_same_thread=False, isolation_level=None
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        if str(database) != ":memory:":
            self._connection.execute("PRAGMA journal_mode = WAL")
        self._lock = threading.RLock()
        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS match_observations (
                observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                match_id TEXT NOT NULL,
                sport_id TEXT,
                kickoff_utc TEXT NOT NULL,
                competition TEXT NOT NULL,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                home_goals INTEGER NOT NULL CHECK(home_goals >= 0),
                away_goals INTEGER NOT NULL CHECK(away_goals >= 0),
                source TEXT NOT NULL,
                retrieved_at_utc TEXT NOT NULL,
                observation_fingerprint TEXT NOT NULL UNIQUE,
                approval_reference TEXT,
                rights_review_reference TEXT,
                authorization_valid_from_utc TEXT,
                authorization_valid_until_utc TEXT,
                terms_version TEXT,
                reviewer_id TEXT,
                reviewed_at_utc TEXT,
                authorization_fingerprint TEXT,
                approved_competitions_json TEXT,
                permitted_purposes_json TEXT,
                inserted_at_utc TEXT NOT NULL DEFAULT
                    (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            );
            CREATE INDEX IF NOT EXISTS idx_match_observations_match_source
                ON match_observations(match_id, source, retrieved_at_utc);
            CREATE TRIGGER IF NOT EXISTS match_observations_no_update
                BEFORE UPDATE ON match_observations
                BEGIN SELECT RAISE(ABORT, 'match observations are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS match_observations_no_delete
                BEFORE DELETE ON match_observations
                BEGIN SELECT RAISE(ABORT, 'match observations are append-only'); END;
        """)
        columns = {row[1] for row in self._connection.execute("PRAGMA table_info(match_observations)").fetchall()}
        if "sport_id" not in columns:
            self._connection.execute("ALTER TABLE match_observations ADD COLUMN sport_id TEXT")
        self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_match_observations_sport_match "
            "ON match_observations(sport_id, match_id, source, retrieved_at_utc)"
        )
        for name in ("approval_reference", "rights_review_reference", "authorization_valid_from_utc", "authorization_valid_until_utc", "terms_version", "reviewer_id", "reviewed_at_utc", "authorization_fingerprint", "approved_competitions_json", "permitted_purposes_json"):
            if name not in columns:
                self._connection.execute("ALTER TABLE match_observations ADD COLUMN " + name + " TEXT")

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def record_observation(self, record: MatchRecord, *, authorization: ProviderAuthorization | None = None, authorized_at_utc=None) -> dict[str, object]:
        payload = _payload(record)
        if authorization is not None:
            if not isinstance(authorization, ProviderAuthorization):
                raise PermissionError("provider rights authorization is required")
            from datetime import datetime
            authorization_time = datetime.now(timezone.utc) if authorized_at_utc is None else authorized_at_utc
            if authorization_time.tzinfo is None or authorization_time.utcoffset() is None:
                raise ValueError("authorized_at_utc must be timezone-aware")
            authorization.authorize(source_name=record.source, competition=record.competition, purpose="collection", at_utc=authorization_time)
            authorization.authorize(source_name=record.source, competition=record.competition, purpose="retention", at_utc=authorization_time)
            payload.update({
                "approval_reference": authorization.approval_reference,
                "rights_review_reference": authorization.rights_review_reference,
                "authorization_valid_from_utc": _utc_iso(authorization.effective_from_utc, "effective_from_utc"),
                "authorization_valid_until_utc": _utc_iso(authorization.effective_until_utc, "effective_until_utc"),
                "terms_version": authorization.terms_version,
                "reviewer_id": authorization.reviewer_id,
                "reviewed_at_utc": _utc_iso(authorization.reviewed_at_utc, "reviewed_at_utc"),
                "authorization_fingerprint": authorization.authorization_fingerprint,
                "approved_competitions_json": json.dumps(sorted(authorization.approved_competitions), separators=(",", ":")),
                "permitted_purposes_json": json.dumps(sorted(authorization.permitted_purposes), separators=(",", ":")),
            })
        fingerprint = _fingerprint(payload)
        values = (
            payload["match_id"], payload.get("sport_id"), payload["kickoff_utc"], payload["competition"],
            payload["home_team"], payload["away_team"], payload["home_goals"],
            payload["away_goals"], payload["source"], payload["retrieved_at_utc"],
            fingerprint, payload.get("approval_reference"),
            payload.get("rights_review_reference"),
            payload.get("authorization_valid_from_utc"),
            payload.get("authorization_valid_until_utc"),
            payload.get("terms_version"), payload.get("reviewer_id"),
            payload.get("reviewed_at_utc"), payload.get("authorization_fingerprint"),
            payload.get("approved_competitions_json"), payload.get("permitted_purposes_json"),
        )
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                existing = self._connection.execute(
                    "SELECT observation_id FROM match_observations "
                    "WHERE observation_fingerprint = ?",
                    (fingerprint,),
                ).fetchone()
                if existing is not None:
                    self._connection.execute("COMMIT")
                    return {
                        "status": "existing_observation_reused",
                        "observation_id": existing["observation_id"],
                        "observation_fingerprint": fingerprint,
                    }
                if not payload.get("sport_id"):
                    raise ValueError("sport_id is required for new persisted observations")
                cursor = self._connection.execute(
                    """INSERT INTO match_observations (
                        match_id, sport_id, kickoff_utc, competition, home_team, away_team,
                        home_goals, away_goals, source, retrieved_at_utc,
                        observation_fingerprint, approval_reference, rights_review_reference,
                        authorization_valid_from_utc, authorization_valid_until_utc,
                        terms_version, reviewer_id, reviewed_at_utc, authorization_fingerprint,
                        approved_competitions_json, permitted_purposes_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    values,
                )
                observation_id = cursor.lastrowid
                self._connection.execute("COMMIT")
                return {
                    "status": "observation_recorded",
                    "observation_id": observation_id,
                    "observation_fingerprint": fingerprint,
                }
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def observations_for_match(self, match_id: str, *, sport_id: str | None = None) -> list[dict[str, object]]:
        if not isinstance(match_id, str) or not match_id.strip():
            raise ValueError("match_id must be non-empty")
        if sport_id is not None:
            try:
                SPORTS.get(sport_id)
            except KeyError as exc:
                raise ValueError(f"unknown sport_id: {sport_id!r}") from exc
        with self._lock:
            query = """SELECT match_id, sport_id, kickoff_utc, competition, home_team, away_team,
                          home_goals, away_goals, source, retrieved_at_utc,
                          observation_fingerprint, inserted_at_utc, approval_reference,
                          rights_review_reference, authorization_valid_from_utc,
                          authorization_valid_until_utc, terms_version, reviewer_id,
                          reviewed_at_utc, authorization_fingerprint,
                          approved_competitions_json, permitted_purposes_json
                   FROM match_observations
                   WHERE match_id = ?"""
            parameters: tuple[object, ...] = (match_id.strip(),)
            if sport_id is not None:
                query += " AND sport_id = ?"
                parameters += (sport_id,)
            query += " ORDER BY sport_id, retrieved_at_utc, observation_id"
            rows = self._connection.execute(query, parameters).fetchall()
        return [dict(row) for row in rows]

    def all_observations(self) -> list[dict[str, object]]:
        """Return a stable snapshot for read-only results quality auditing."""
        with self._lock:
            rows = self._connection.execute(
                """SELECT match_id, sport_id, kickoff_utc, competition, home_team, away_team,
                          home_goals, away_goals, source, retrieved_at_utc,
                          observation_fingerprint, inserted_at_utc, approval_reference,
                          rights_review_reference, authorization_valid_from_utc,
                          authorization_valid_until_utc, terms_version, reviewer_id,
                          reviewed_at_utc, authorization_fingerprint,
                          approved_competitions_json, permitted_purposes_json
                   FROM match_observations
                   ORDER BY sport_id, match_id, retrieved_at_utc, observation_id"""
            ).fetchall()
        return [dict(row) for row in rows]

    def observation_count(self) -> int:
        with self._lock:
            row = self._connection.execute(
                "SELECT COUNT(*) AS count FROM match_observations"
            ).fetchone()
        return int(row["count"])
