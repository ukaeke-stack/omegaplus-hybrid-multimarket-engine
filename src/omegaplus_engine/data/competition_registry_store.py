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

    def __init__(
        self, database: str | Path = ":memory:", *, read_only: bool = False
    ) -> None:
        """Open the registry, optionally enforcing SQLite-level read-only access.

        Read-only mode requires an existing on-disk database. It uses SQLite's
        URI mode=ro (with a properly escaped file URI), skips journal changes and
        all schema initialization, and lets SQLite reject every write attempt.
        """
        self._read_only = read_only
        if read_only:
            if str(database) == ":memory:":
                raise ValueError("read-only mode requires an existing file-backed database")
            database_path = Path(database).expanduser().resolve()
            if not database_path.is_file():
                raise FileNotFoundError(f"registry database does not exist: {database_path}")
            connection_target = database_path.as_uri() + "?mode=ro"
        else:
            connection_target = str(database)
        self._db = sqlite3.connect(
            connection_target, uri=read_only, check_same_thread=False,
            isolation_level=None,
        )
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        if not read_only and str(database) != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
        self._lock = threading.RLock()
        if not read_only:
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
                -- JSON dimensions are queried as exact-match predicates by the admin
                -- coverage filters. Expression indexes avoid a full catalogue scan
                -- as global competition discovery grows.
                CREATE INDEX IF NOT EXISTS idx_global_competitions_country
                    ON global_competitions(json_extract(payload_json, '$.country_code'));
                CREATE INDEX IF NOT EXISTS idx_global_competitions_gender
                    ON global_competitions(json_extract(payload_json, '$.gender'));
                CREATE INDEX IF NOT EXISTS idx_global_competitions_age_group
                    ON global_competitions(json_extract(payload_json, '$.age_group'));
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

    def register_catalogue_batch(
        self,
        records: list[tuple[CompetitionIdentity, tuple[CompetitionSeason, ...]]],
    ) -> dict[str, int]:
        """Atomically register a prevalidated catalogue and its season records.

        The whole batch commits or rolls back as one SQLite transaction. Exact
        replays are idempotent; conflicting canonical identities, provider
        crosswalks, or season metadata abort the entire batch.
        """
        if not isinstance(records, list):
            raise TypeError("records must be a list")
        prepared = []
        seen_competitions: set[tuple[str, str]] = set()
        seen_provider_refs: set[tuple[str, str, str]] = set()
        seen_seasons: set[tuple[str, str, str]] = set()
        for identity, seasons in records:
            if not isinstance(identity, CompetitionIdentity):
                raise TypeError("each record identity must be a CompetitionIdentity")
            if not isinstance(seasons, tuple) or any(
                not isinstance(season, CompetitionSeason) for season in seasons
            ):
                raise TypeError("each record seasons value must be a tuple of CompetitionSeason")
            if identity.identity in seen_competitions:
                raise ValueError("catalogue batch contains duplicate canonical competition identities")
            seen_competitions.add(identity.identity)
            for ref in identity.provider_references:
                ref_key = (identity.sport_id, ref.provider, ref.provider_competition_id)
                if ref_key in seen_provider_refs:
                    raise ValueError("catalogue batch contains duplicate provider references")
                seen_provider_refs.add(ref_key)
            for season in seasons:
                if (season.sport_id, season.competition_id) != identity.identity:
                    raise ValueError("season identity does not match its parent competition")
                if season.identity in seen_seasons:
                    raise ValueError("catalogue batch contains duplicate season identities")
                seen_seasons.add(season.identity)
            payload = _json(_competition_payload(identity))
            prepared.append((identity, seasons, payload, _digest(payload)))

        registered = existing = seasons_registered = seasons_existing = 0
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                for identity, seasons, payload, fingerprint in prepared:
                    row = self._db.execute(
                        "SELECT payload_sha256 FROM global_competitions "
                        "WHERE sport_id=? AND competition_id=?",
                        identity.identity,
                    ).fetchone()
                    if row:
                        if row["payload_sha256"] != fingerprint:
                            raise ValueError(
                                "canonical competition identity already exists with different metadata"
                            )
                        existing += 1
                    else:
                        for ref in identity.provider_references:
                            collision = self._db.execute(
                                """SELECT competition_id FROM competition_provider_crosswalk
                                   WHERE sport_id=? AND provider=? AND provider_competition_id=?""",
                                (identity.sport_id, ref.provider, ref.provider_competition_id),
                            ).fetchone()
                            if collision and collision["competition_id"] != identity.competition_id:
                                raise ValueError(
                                    "provider competition reference already maps to another canonical competition"
                                )
                        self._db.execute(
                            """INSERT INTO global_competitions
                               (sport_id,competition_id,payload_json,payload_sha256,coverage_level)
                               VALUES (?,?,?,?,?)""",
                            (*identity.identity, payload, fingerprint, identity.coverage_level),
                        )
                        for ref in identity.provider_references:
                            self._db.execute(
                                """INSERT INTO competition_provider_crosswalk
                                   (sport_id,provider,provider_competition_id,competition_id,retrieved_at_utc)
                                   VALUES (?,?,?,?,?)""",
                                (identity.sport_id, ref.provider, ref.provider_competition_id,
                                 identity.competition_id, ref.retrieved_at_utc.isoformat()),
                            )
                        registered += 1

                    for season in seasons:
                        season_payload = {
                            "sport_id": season.sport_id, "competition_id": season.competition_id,
                            "season_id": season.season_id, "label": season.label,
                            "start_date": season.start_date.isoformat() if season.start_date else None,
                            "end_date": season.end_date.isoformat() if season.end_date else None,
                            "status": season.status, "source_reference": season.source_reference,
                        }
                        season_hash = _digest(_json(season_payload))
                        current = self._db.execute(
                            """SELECT season_sha256 FROM competition_seasons
                               WHERE sport_id=? AND competition_id=? AND season_id=?""",
                            season.identity,
                        ).fetchone()
                        if current:
                            if current["season_sha256"] != season_hash:
                                raise ValueError(
                                    "season identity already exists with different metadata"
                                )
                            seasons_existing += 1
                        else:
                            self._db.execute(
                                """INSERT INTO competition_seasons
                                   (sport_id,competition_id,season_id,label,start_date,end_date,status,
                                    source_reference,season_sha256)
                                   VALUES (?,?,?,?,?,?,?,?,?)""",
                                (*season.identity, season.label,
                                 season.start_date.isoformat() if season.start_date else None,
                                 season.end_date.isoformat() if season.end_date else None,
                                 season.status, season.source_reference, season_hash),
                            )
                            seasons_registered += 1
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return {
            "competitions_registered": registered,
            "competitions_already_present": existing,
            "season_records_registered": seasons_registered,
            "season_records_already_present": seasons_existing,
        }

    def health_report(self) -> dict[str, object]:
        """Return read-only SQLite capability and integrity diagnostics.

        This is an operational diagnostic, not a production-readiness approval.
        It deliberately does not expose database paths or connection secrets.
        """
        with self._lock:
            foreign_keys_enabled = bool(
                self._db.execute("PRAGMA foreign_keys").fetchone()[0]
            )
            journal_mode = str(
                self._db.execute("PRAGMA journal_mode").fetchone()[0]
            ).lower()
            quick_check = str(
                self._db.execute("PRAGMA quick_check").fetchone()[0]
            )
            try:
                json_extract_available = (
                    self._db.execute("SELECT json_extract(?, '$.probe')", ('{"probe":1}',)).fetchone()[0]
                    == 1
                )
            except sqlite3.DatabaseError:
                json_extract_available = False
            competition_indexes = {
                str(row["name"])
                for row in self._db.execute(
                    "PRAGMA index_list('global_competitions')"
                ).fetchall()
            }
            crosswalk_indexes = {
                str(row["name"])
                for row in self._db.execute(
                    "PRAGMA index_list('competition_provider_crosswalk')"
                ).fetchall()
            }
        required_competition_indexes = {
            "idx_global_competitions_country",
            "idx_global_competitions_gender",
            "idx_global_competitions_age_group",
        }
        required_crosswalk_indexes = {"idx_competition_crosswalk_canonical"}
        missing_indexes = sorted(
            (required_competition_indexes - competition_indexes)
            | (required_crosswalk_indexes - crosswalk_indexes)
        )
        checks = {
            "foreign_keys_enabled": foreign_keys_enabled,
            "json_extract_available": json_extract_available,
            "quick_check_ok": quick_check == "ok",
            "required_indexes_present": not missing_indexes,
        }
        return {
            "status": "healthy" if all(checks.values()) else "degraded",
            "checks": checks,
            "journal_mode": journal_mode,
            "missing_indexes": missing_indexes,
            "interpretation": "sqlite_store_diagnostics_only_not_production_readiness",
        }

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
                          coverage_level: str | None = None,
                          limit: int | None = None,
                          offset: int = 0) -> list[dict[str, object]]:
        """List matching records using indexed SQL predicates where available."""
        if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500):
            raise ValueError("limit must be an integer between 1 and 500")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        clauses: list[str] = []
        values: list[object] = []
        for column, value in (("sport_id", sport_id), ("coverage_level", coverage_level)):
            if value is not None:
                clauses.append(f"{column}=?")
                values.append(value)
        for field, value in (("country_code", country_code), ("gender", gender),
                             ("age_group", age_group)):
            if value is not None:
                clauses.append(f"json_extract(payload_json, '$.{field}')=?")
                values.append(value)
        query = (
            "SELECT sport_id,competition_id,payload_json,payload_sha256,coverage_level "
            "FROM global_competitions"
        )
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY sport_id,competition_id"
        if limit is not None:
            query += " LIMIT ? OFFSET ?"
            values.extend((limit, offset))
        elif offset:
            query += " LIMIT -1 OFFSET ?"
            values.append(offset)
        with self._lock:
            rows = self._db.execute(query, values).fetchall()
        return [
            {
                **json.loads(row["payload_json"]),
                "payload_sha256": row["payload_sha256"],
                "coverage_level": row["coverage_level"],
            }
            for row in rows
        ]

    def count_competitions(self, *, sport_id: str | None = None,
                           country_code: str | None = None,
                           gender: str | None = None,
                           age_group: str | None = None,
                           coverage_level: str | None = None) -> int:
        """Count filtered catalogue records without materializing their payloads."""
        clauses: list[str] = []
        values: list[object] = []
        for column, value in (("sport_id", sport_id), ("coverage_level", coverage_level)):
            if value is not None:
                clauses.append(f"{column}=?")
                values.append(value)
        for field, value in (("country_code", country_code), ("gender", gender),
                             ("age_group", age_group)):
            if value is not None:
                clauses.append(f"json_extract(payload_json, '$.{field}')=?")
                values.append(value)
        query = "SELECT COUNT(*) FROM global_competitions"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        with self._lock:
            return int(self._db.execute(query, values).fetchone()[0])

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

    def list_seasons_for_competitions(
        self, identities: list[tuple[str, str]]
    ) -> dict[tuple[str, str], list[dict[str, object]]]:
        """Fetch seasons for a page of competitions with bounded SQL round-trips."""
        if not isinstance(identities, list):
            raise TypeError("identities must be a list")
        if any(
            not isinstance(identity, tuple) or len(identity) != 2
            or not all(isinstance(value, str) and value for value in identity)
            for identity in identities
        ):
            raise ValueError("each identity must be a (sport_id, competition_id) string pair")
        unique = list(dict.fromkeys(identities))
        result: dict[tuple[str, str], list[dict[str, object]]] = {
            identity: [] for identity in unique
        }
        # Stay below SQLite builds with the historical 999 bind-variable limit.
        with self._lock:
            for start in range(0, len(unique), 400):
                chunk = unique[start:start + 400]
                if not chunk:
                    continue
                values_sql = ",".join("(?,?)" for _ in chunk)
                values = [value for identity in chunk for value in identity]
                rows = self._db.execute(
                    f"""WITH requested(sport_id,competition_id) AS (VALUES {values_sql})
                        SELECT s.sport_id,s.competition_id,s.season_id,s.label,
                               s.start_date,s.end_date,s.status,s.source_reference,s.season_sha256
                        FROM competition_seasons s
                        JOIN requested r USING (sport_id,competition_id)
                        ORDER BY s.sport_id,s.competition_id,s.start_date,s.season_id""",
                    values,
                ).fetchall()
                for row in rows:
                    identity = (str(row["sport_id"]), str(row["competition_id"]))
                    result[identity].append({
                        key: row[key] for key in (
                            "season_id", "label", "start_date", "end_date",
                            "status", "source_reference", "season_sha256",
                        )
                    })
        return result

    def list_seasons(self, sport_id: str, competition_id: str) -> list[dict[str, object]]:
        with self._lock:
            rows = self._db.execute(
                """SELECT season_id,label,start_date,end_date,status,source_reference,season_sha256
                   FROM competition_seasons WHERE sport_id=? AND competition_id=?
                   ORDER BY start_date,season_id""",
                (sport_id, competition_id),
            ).fetchall()
        return [dict(row) for row in rows]
