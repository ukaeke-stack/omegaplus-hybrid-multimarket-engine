"""Durable SQLite persistence for global competitions and their seasons.

Canonical identities and provider crosswalks are immutable. Conflicting provider
IDs are rejected rather than silently reassigned. Season metadata is likewise
append-only; corrections require an explicit future review/versioning workflow.
"""
from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path
import sqlite3
import threading

from omegaplus_engine.data.global_competition_registry import (
    CompetitionIdentity,
    ProviderCompetitionReference,
)
from omegaplus_engine.data.competition_seasons import CompetitionSeason


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _competition_payload(item: CompetitionIdentity) -> dict[str, object]:
    return {
        "competition_id": item.competition_id,
        "sport_id": item.sport_id,
        "name": item.name,
        "competition_type": item.competition_type,
        "scope": item.scope,
        "country_code": item.country_code,
        "country_name": item.country_name,
        "region": item.region,
        "gender": item.gender,
        "age_group": item.age_group,
        "provider_references": [
            {
                "provider": ref.provider,
                "provider_competition_id": ref.provider_competition_id,
                "retrieved_at_utc": ref.retrieved_at_utc.isoformat(),
            }
            for ref in item.provider_references
        ],
        "coverage": {
            "fixtures_available": item.coverage.fixtures_available,
            "results_available": item.coverage.results_available,
            "kickoff_timestamps_verified": item.coverage.kickoff_timestamps_verified,
            "result_availability_timestamps_verified": item.coverage.result_availability_timestamps_verified,
            "rights_review_reference": item.coverage.rights_review_reference,
            "chronological_validation_reference": item.coverage.chronological_validation_reference,
            "validated_market_ids": list(item.coverage.validated_market_ids),
        },
    }


class CompetitionRegistryStore:
    """Thread-safe durable registry using SQLite with immutable records."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        if str(database) != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
        self._lock = threading.RLock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS global_competitions (
                sport_id TEXT NOT NULL,
                competition_id TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                coverage_level TEXT NOT NULL CHECK(coverage_level IN
                    ('registered','discovered','tracked','integrated','research_eligible')),
                inserted_at_utc TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                PRIMARY KEY (sport_id, competition_id),
                UNIQUE (sport_id, competition_id, payload_sha256)
            );
            CREATE TABLE IF NOT EXISTS competition_provider_crosswalk (
                sport_id TEXT NOT NULL,
                provider TEXT NOT NULL,
                provider_competition_id TEXT NOT NULL,
                competition_id TEXT NOT NULL,
                retrieved_at_utc TEXT NOT NULL,
                PRIMARY KEY (sport_id, provider, provider_competition_id),
                FOREIGN KEY (sport_id, competition_id)
                    REFERENCES global_competitions(sport_id, competition_id)
            );
            CREATE INDEX IF NOT EXISTS idx_competition_crosswalk_canonical
                ON competition_provider_crosswalk(sport_id, competition_id);
            CREATE TABLE IF NOT EXISTS competition_seasons (
                sport_id TEXT NOT NULL,
                competition_id TEXT NOT NULL,
                season_id TEXT NOT NULL,
                label TEXT NOT NULL,
                start_date TEXT,
                end_date TEXT,
                status TEXT NOT NULL CHECK(status IN
                    ('unknown','scheduled','in_progress','completed')),
                source_reference TEXT,
                season_sha256 TEXT NOT NULL,
                inserted_at_utc TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                PRIMARY KEY (sport_id, competition_id, season_id),
                FOREIGN KEY (sport_id, competition_id)
                    REFERENCES global_competitions(sport_id, competition_id)
            );
            CREATE TRIGGER IF NOT EXISTS global_competitions_no_update
                BEFORE UPDATE ON global_competitions
                BEGIN SELECT RAISE(ABORT, 'competition identities are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS global_competitions_no_delete
                BEFORE DELETE ON global_competitions
                BEGIN SELECT RAISE(ABORT, 'competition identities are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS competition_crosswalk_no_update
                BEFORE UPDATE ON competition_provider_crosswalk
                BEGIN SELECT RAISE(ABORT, 'provider crosswalks are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS competition_crosswalk_no_delete
                BEFORE DELETE ON competition_provider_crosswalk
                BEGIN SELECT RAISE(ABORT, 'provider crosswalks are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS competition_seasons_no_update
                BEFORE UPDATE ON competition_seasons
                BEGIN SELECT RAISE(ABORT, 'competition seasons are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS competition_seasons_no_delete
                BEFORE DELETE ON competition_seasons
                BEGIN SELECT RAISE(ABORT, 'competition seasons are immutable'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def register(self, item: CompetitionIdentity) -> dict[str, object]:
        if not isinstance(item, CompetitionIdentity):
            raise TypeError("item must be a CompetitionIdentity")
        payload = _json(_competition_payload(item))
        fingerprint = _digest(payload)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                existing = self._db.execute(
                    "SELECT payload_sha256 FROM global_competitions WHERE sport_id=? AND competition_id=?",
                    item.identity,
                ).fetchone()
                if existing:
                    if existing["payload_sha256"] == fingerprint:
                        self._db.execute("COMMIT")
                        return {"status": "existing", "competition_id": item.competition_id}
                    raise ValueError("canonical competition identity already exists with different metadata")
                for ref in item.provider_references:
                    collision = self._db.execute(
                        """SELECT competition_id FROM competition_provider_crosswalk
                           WHERE sport_id=? AND provider=? AND provider_competition_id=?""",
                        (item.sport_id, ref.provider, ref.provider_competition_id),
                    ).fetchone()
                    if collision and collision["competition_id"] != item.competition_id:
                        raise ValueError("provider competition reference already maps to another canonical competition")
                self._db.execute(
                    """INSERT INTO global_competitions
                       (sport_id,competition_id,payload_json,payload_sha256,coverage_level)
                       VALUES (?,?,?,?,?)""",
                    (*item.identity, payload, fingerprint, item.coverage_level),
                )
                for ref in item.provider_references:
                    self._db.execute(
                        """INSERT INTO competition_provider_crosswalk
                           (sport_id,provider,provider_competition_id,competition_id,retrieved_at_utc)
                           VALUES (?,?,?,?,?)""",
                        (item.sport_id, ref.provider, ref.provider_competition_id,
                         item.competition_id, ref.retrieved_at_utc.isoformat()),
                    )
                self._db.execute("COMMIT")
                return {"status": "registered", "competition_id": item.competition_id,
                        "payload_sha256": fingerprint}
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def add_season(self, season: CompetitionSeason) -> dict[str, object]:
        if not isinstance(season, CompetitionSeason):
            raise TypeError("season must be a CompetitionSeason")
        payload = {
            "sport_id": season.sport_id, "competition_id": season.competition_id,
            "season_id": season.season_id, "label": season.label,
            "start_date": season.start_date.isoformat() if season.start_date else None,
            "end_date": season.end_date.isoformat() if season.end_date else None,
            "status": season.status, "source_reference": season.source_reference,
        }
        fingerprint = _digest(_json(payload))
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                parent = self._db.execute(
                    "SELECT 1 FROM global_competitions WHERE sport_id=? AND competition_id=?",
                    (season.sport_id, season.competition_id),
                ).fetchone()
                if not parent:
                    raise KeyError("competition must be registered before its seasons")
                existing = self._db.execute(
                    """SELECT season_sha256 FROM competition_seasons
                       WHERE sport_id=? AND competition_id=? AND season_id=?""",
                    season.identity,
                ).fetchone()
                if existing:
                    if existing["season_sha256"] == fingerprint:
                        self._db.execute("COMMIT")
                        return {"status": "existing", "season_id": season.season_id}
                    raise ValueError("season identity already exists with different metadata")
                self._db.execute(
                    """INSERT INTO competition_seasons
                       (sport_id,competition_id,season_id,label,start_date,end_date,status,
                        source_reference,season_sha256)
                       VALUES (?,?,?,?,?,?,?,?,?)""",
                    (*season.identity, season.label,
                     season.start_date.isoformat() if season.start_date else None,
                     season.end_date.isoformat() if season.end_date else None,
                     season.status, season.source_reference, fingerprint),
                )
                self._db.execute("COMMIT")
                return {"status": "registered", "season_id": season.season_id,
                        "season_sha256": fingerprint}
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def get_by_provider(self, sport_id: str, provider: str, provider_id: str) -> dict[str, object] | None:
        with self._lock:
            row = self._db.execute(
                """SELECT c.payload_json,c.payload_sha256,c.coverage_level
                   FROM competition_provider_crosswalk x
                   JOIN global_competitions c USING (sport_id,competition_id)
                   WHERE x.sport_id=? AND x.provider=? AND x.provider_competition_id=?""",
                (sport_id, provider, provider_id),
            ).fetchone()
        if row is None:
            return None
        return {**json.loads(row["payload_json"]), "payload_sha256": row["payload_sha256"],
                "coverage_level": row["coverage_level"]}

    def list_competitions(self, *, sport_id: str | None = None,
                          country_code: str | None = None,
                          gender: str | None = None,
                          age_group: str | None = None,
                          coverage_level: str | None = None) -> list[dict[str, object]]:
        filters = []
        values: list[object] = []
        if sport_id is not None:
            filters.append("sport_id=?")
            values.append(sport_id)
        if coverage_level is not None:
            filters.append("coverage_level=?")
            values.append(coverage_level)
        rows = self._db.execute(
            "SELECT sport_id,competition_id,payload_json,payload_sha256,coverage_level "
            "FROM global_competitions ORDER BY sport_id,competition_id"
        ).fetchall()
        results = []
        for row in rows:
            payload = json.loads(row["payload_json"])
            if sport_id is not None and row["sport_id"] != sport_id:
                continue
            if coverage_level is not None and row["coverage_level"] != coverage_level:
                continue
            if country_code is not None and payload.get("country_code") != country_code:
                continue
            if gender is not None and payload.get("gender") != gender:
                continue
            if age_group is not None and payload.get("age_group") != age_group:
                continue
            results.append({**payload, "payload_sha256": row["payload_sha256"],
                            "coverage_level": row["coverage_level"]})
        return results

    def coverage_report(self, *, sport_id: str | None = None) -> dict[str, object]:
        """Return deterministic catalogue counts by evidence and geography dimensions.

        Counts describe registry records only. They are not fixture totals,
        provider entitlement, historical completeness or model-readiness claims.
        """
        competitions = self.list_competitions(sport_id=sport_id)
        def counts(field: str, *, nested: str | None = None) -> dict[str, int]:
            result: dict[str, int] = {}
            for item in competitions:
                value = item.get(field)
                if nested is not None and isinstance(value, dict):
                    value = value.get(nested)
                key = str(value) if value not in (None, "") else "unspecified"
                result[key] = result.get(key, 0) + 1
            return dict(sorted(result.items()))

        return {
            "sport_filter": sport_id,
            "total_competitions": len(competitions),
            "by_sport": counts("sport_id"),
            "by_country": counts("country_code"),
            "by_gender": counts("gender"),
            "by_age_group": counts("age_group"),
            "by_scope": counts("scope"),
            "by_coverage_level": counts("coverage_level"),
            "by_competition_type": counts("competition_type"),
            "interpretation": "catalogue_counts_only_not_prediction_readiness",
        }

    def list_seasons(self, sport_id: str, competition_id: str) -> list[dict[str, object]]:
        with self._lock:
            rows = self._db.execute(
                """SELECT season_id,label,start_date,end_date,status,source_reference,season_sha256
                   FROM competition_seasons WHERE sport_id=? AND competition_id=?
                   ORDER BY start_date,season_id""",
                (sport_id, competition_id),
            ).fetchall()
        return [dict(row) for row in rows]
