"""API-Football per-fixture statistics normalization and append-only storage.

Statistics are observations, not settled market outcomes. Missing values remain
missing; no goals, possession, or other proxy is substituted for shots, corners,
or cards. Provider coverage and licensing must be established separately.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import threading
from typing import Callable

from omegaplus_engine.data.api_football import ApiFootballClient
from omegaplus_engine.data.provider_authorization import ProviderAuthorization


_METRIC_CODES = {
    "total shots": "total_shots",
    "shots on goal": "shots_on_target",
    "shots off goal": "shots_off_target",
    "blocked shots": "blocked_shots",
    "corner kicks": "corners",
    "yellow cards": "yellow_cards",
    "red cards": "red_cards",
    "fouls": "fouls",
    "offsides": "offsides",
    "goalkeeper saves": "goalkeeper_saves",
}
_COUNT_METRICS = frozenset(_METRIC_CODES.values())
MAX_STATISTICS_BATCH_SIZE = 50


@dataclass(frozen=True, slots=True)
class FixtureStatistic:
    provider_label: str
    metric_code: str | None
    raw_value: str | int | float | None
    numeric_value: int | None


@dataclass(frozen=True, slots=True)
class TeamFixtureStatistics:
    fixture_id: str
    team_id: int
    team_name: str
    source: str
    retrieved_at_utc: datetime
    statistics: tuple[FixtureStatistic, ...]


def _aware_utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def fixture_statistics_to_records(
    fixture_id: int,
    response: Sequence[dict],
    *,
    retrieved_at_utc: datetime,
) -> tuple[TeamFixtureStatistics, ...]:
    """Normalize API-Football team-statistics rows without inventing missing data."""
    if isinstance(fixture_id, bool) or not isinstance(fixture_id, int) or fixture_id <= 0:
        raise ValueError("fixture_id must be a positive integer")
    if not isinstance(response, Sequence) or isinstance(response, (str, bytes, bytearray)):
        raise ValueError("statistics response must be a sequence")
    retrieved = _aware_utc(retrieved_at_utc, "retrieved_at_utc")
    records: list[TeamFixtureStatistics] = []
    seen_teams: set[int] = set()
    for index, row in enumerate(response):
        if not isinstance(row, dict):
            raise ValueError(f"statistics response row {index} must be an object")
        team = row.get("team")
        stats = row.get("statistics")
        if not isinstance(team, dict) or not isinstance(stats, list):
            raise ValueError(f"statistics response row {index} has an invalid shape")
        team_id = team.get("id")
        team_name = team.get("name")
        if isinstance(team_id, bool) or not isinstance(team_id, int) or team_id <= 0:
            raise ValueError(f"statistics response row {index} has an invalid team ID")
        if team_id in seen_teams:
            raise ValueError(f"duplicate team ID in fixture statistics: {team_id}")
        seen_teams.add(team_id)
        if not isinstance(team_name, str) or not team_name.strip():
            raise ValueError(f"statistics response row {index} has an invalid team name")

        values: list[FixtureStatistic] = []
        seen_labels: set[str] = set()
        for stat_index, stat in enumerate(stats):
            if not isinstance(stat, dict):
                raise ValueError(f"statistics row {index}:{stat_index} must be an object")
            label = stat.get("type")
            raw = stat.get("value")
            if not isinstance(label, str) or not label.strip():
                raise ValueError(f"statistics row {index}:{stat_index} has an invalid type label")
            label = label.strip()
            normalized_label = label.casefold()
            if normalized_label in seen_labels:
                raise ValueError(f"duplicate statistic label for team {team_id}: {label}")
            seen_labels.add(normalized_label)
            if isinstance(raw, bool) or not (
                raw is None or isinstance(raw, (str, int, float))
            ):
                raise ValueError(f"statistic value for {label} is not a supported scalar")
            if isinstance(raw, float) and not math.isfinite(raw):
                raise ValueError(f"statistic value for {label} is not finite")
            code = _METRIC_CODES.get(normalized_label)
            numeric = raw if code in _COUNT_METRICS and isinstance(raw, int) else None
            if isinstance(raw, int) and isinstance(raw, bool):
                numeric = None
            if code in _COUNT_METRICS and raw is not None and numeric is None:
                raise ValueError(f"count statistic {label} must be a non-negative integer or null")
            if numeric is not None and numeric < 0:
                raise ValueError(f"count statistic {label} cannot be negative")
            values.append(FixtureStatistic(
                provider_label=label,
                metric_code=code,
                raw_value=raw,
                numeric_value=numeric,
            ))
        records.append(TeamFixtureStatistics(
            fixture_id=f"api-football:{fixture_id}",
            team_id=team_id,
            team_name=team_name.strip(),
            source="api-football",
            retrieved_at_utc=retrieved,
            statistics=tuple(values),
        ))
    if len(records) > 2:
        raise ValueError("fixture statistics cannot contain more than two teams")
    return tuple(records)


class FixtureStatisticsStore:
    """Append-only SQLite store for provider metric observations."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        if str(database) != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
        self._lock = threading.RLock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS fixture_statistics_observations (
                observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                fixture_id TEXT NOT NULL,
                team_id INTEGER NOT NULL CHECK(team_id > 0),
                team_name TEXT NOT NULL,
                metric_code TEXT,
                provider_label TEXT NOT NULL,
                raw_value_json TEXT NOT NULL,
                numeric_value INTEGER,
                source TEXT NOT NULL,
                retrieved_at_utc TEXT NOT NULL,
                competition TEXT,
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
                fingerprint TEXT NOT NULL UNIQUE
            );
            CREATE INDEX IF NOT EXISTS idx_fixture_stats_fixture
                ON fixture_statistics_observations(fixture_id, retrieved_at_utc);
            CREATE TRIGGER IF NOT EXISTS fixture_statistics_no_update
                BEFORE UPDATE ON fixture_statistics_observations
                BEGIN SELECT RAISE(ABORT, 'fixture statistics are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_statistics_no_delete
                BEFORE DELETE ON fixture_statistics_observations
                BEGIN SELECT RAISE(ABORT, 'fixture statistics are append-only'); END;
        """)
        # Existing local databases predate authorization provenance. Add nullable
        # columns without rewriting historical observations or implying approval.
        columns = {row[1] for row in self._db.execute("PRAGMA table_info(fixture_statistics_observations)").fetchall()}
        for name in ("competition", "approval_reference", "rights_review_reference", "authorization_valid_from_utc", "authorization_valid_until_utc", "terms_version", "reviewer_id", "reviewed_at_utc", "authorization_fingerprint", "approved_competitions_json", "permitted_purposes_json"):
            if name not in columns:
                self._db.execute("ALTER TABLE fixture_statistics_observations ADD COLUMN " + name + " TEXT")

    def record_team_statistics(self, record: TeamFixtureStatistics, *, authorization: ProviderAuthorization | None = None, competition: str | None = None, authorized_at_utc: datetime | None = None) -> dict[str, int]:
        if not isinstance(record, TeamFixtureStatistics):
            raise ValueError("record must be TeamFixtureStatistics")
        retrieved = _aware_utc(record.retrieved_at_utc, "retrieved_at_utc")
        provenance: dict[str, str | None] = {"competition": None, "approval_reference": None, "rights_review_reference": None, "authorization_valid_from_utc": None, "authorization_valid_until_utc": None}
        extended_provenance: dict[str, str] = {}
        if authorization is not None:
            if not isinstance(authorization, ProviderAuthorization):
                raise PermissionError("provider rights authorization is required")
            if not isinstance(competition, str) or not competition.strip():
                raise PermissionError("competition is required for authorized statistics persistence")
            authorized_at = _aware_utc(authorized_at_utc or datetime.now(timezone.utc), "authorized_at_utc")
            authorization.authorize(source_name=record.source, competition=competition.strip(), purpose="collection", at_utc=authorized_at)
            authorization.authorize(source_name=record.source, competition=competition.strip(), purpose="retention", at_utc=authorized_at)
            provenance = {"competition": competition.strip(), "approval_reference": authorization.approval_reference, "rights_review_reference": authorization.rights_review_reference, "authorization_valid_from_utc": authorization.effective_from_utc.isoformat(), "authorization_valid_until_utc": authorization.effective_until_utc.isoformat()}
            extended_provenance = {
                "terms_version": authorization.terms_version,
                "reviewer_id": authorization.reviewer_id,
                "reviewed_at_utc": authorization.reviewed_at_utc.isoformat().replace("+00:00", "Z"),
                "authorization_fingerprint": authorization.authorization_fingerprint,
                "approved_competitions_json": json.dumps(sorted(authorization.approved_competitions), separators=(",", ":")),
                "permitted_purposes_json": json.dumps(sorted(authorization.permitted_purposes), separators=(",", ":")),
            }
        if not all(
            isinstance(value, str) and value.strip()
            for value in (record.fixture_id, record.team_name, record.source)
        ):
            raise ValueError("fixture_id, team_name and source must be non-empty strings")
        if isinstance(record.team_id, bool) or not isinstance(record.team_id, int) or record.team_id <= 0:
            raise ValueError("team_id must be a positive integer")
        if not isinstance(record.statistics, tuple):
            raise ValueError("statistics must be a tuple")
        for item in record.statistics:
            if not isinstance(item, FixtureStatistic):
                raise ValueError("statistics entries must be FixtureStatistic values")
            if not isinstance(item.provider_label, str) or not item.provider_label.strip():
                raise ValueError("provider statistic labels must be non-empty")
            expected_code = _METRIC_CODES.get(item.provider_label.casefold())
            if item.metric_code != expected_code:
                raise ValueError("metric_code does not match the provider statistic label")
            if isinstance(item.raw_value, bool) or not (
                item.raw_value is None or isinstance(item.raw_value, (str, int, float))
            ):
                raise ValueError("raw statistic value must be a JSON scalar or null")
            if isinstance(item.raw_value, float) and not math.isfinite(item.raw_value):
                raise ValueError("raw statistic value must be finite")
            expected_numeric = (
                item.raw_value
                if item.metric_code in _COUNT_METRICS and isinstance(item.raw_value, int)
                else None
            )
            if isinstance(item.numeric_value, bool) or (
                item.numeric_value is not None and not isinstance(item.numeric_value, int)
            ):
                raise ValueError("numeric_value must be an integer or null")
            if item.numeric_value != expected_numeric:
                raise ValueError("numeric_value is inconsistent with the raw provider value")
            if expected_numeric is not None and expected_numeric < 0:
                raise ValueError("count statistic cannot be negative")
        inserted = reused = 0
        with self._lock:
            for item in record.statistics:
                payload = {
                    "fixture_id": record.fixture_id,
                    "team_id": record.team_id,
                    "team_name": record.team_name.strip(),
                    "metric_code": item.metric_code,
                    "provider_label": item.provider_label,
                    "raw_value": item.raw_value,
                    "numeric_value": item.numeric_value,
                    "source": record.source.strip(),
                    "retrieved_at_utc": retrieved.isoformat().replace("+00:00", "Z"),
                    **provenance,
                    **extended_provenance,
                }
                canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
                fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
                cur = self._db.execute(
                    """INSERT OR IGNORE INTO fixture_statistics_observations
                    (fixture_id,team_id,team_name,metric_code,provider_label,raw_value_json,
                     numeric_value,source,retrieved_at_utc,competition,approval_reference,
                     rights_review_reference,authorization_valid_from_utc,
                     authorization_valid_until_utc,terms_version,reviewer_id,
                     reviewed_at_utc,authorization_fingerprint,approved_competitions_json,
                     permitted_purposes_json,fingerprint)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        payload["fixture_id"], payload["team_id"], payload["team_name"],
                        payload["metric_code"], payload["provider_label"],
                        json.dumps(payload["raw_value"], allow_nan=False),
                        payload["numeric_value"], payload["source"],
                        payload["retrieved_at_utc"], payload["competition"],
                        payload["approval_reference"], payload["rights_review_reference"],
                        payload["authorization_valid_from_utc"],
                        payload["authorization_valid_until_utc"],
                        payload.get("terms_version"), payload.get("reviewer_id"),
                        payload.get("reviewed_at_utc"), payload.get("authorization_fingerprint"),
                        payload.get("approved_competitions_json"), payload.get("permitted_purposes_json"),
                        fingerprint,
                    ),
                )
                inserted += int(cur.rowcount == 1)
                reused += int(cur.rowcount == 0)
        return {"observations_new": inserted, "observations_reused": reused}

    def record_team_statistics_batch(
        self,
        records: Sequence[TeamFixtureStatistics],
        *,
        authorization: ProviderAuthorization,
        competition: str,
        authorized_at_utc: datetime,
    ) -> dict[str, int]:
        """Persist one fixture's complete provider response atomically."""
        if not isinstance(records, Sequence) or isinstance(records, (str, bytes, bytearray)) or not records:
            raise ValueError("records must be a non-empty sequence")
        if any(not isinstance(record, TeamFixtureStatistics) for record in records):
            raise ValueError("records must contain TeamFixtureStatistics values")
        if len({record.fixture_id for record in records}) != 1:
            raise ValueError("a statistics batch must contain exactly one fixture")
        if len({record.team_id for record in records}) != len(records):
            raise ValueError("a statistics batch cannot contain duplicate team IDs")
        if len({record.source for record in records}) != 1:
            raise ValueError("a statistics batch must contain exactly one provider")
        if len({record.retrieved_at_utc for record in records}) != 1:
            raise ValueError("a statistics batch must share one retrieval timestamp")
        if not isinstance(authorization, ProviderAuthorization):
            raise PermissionError("provider rights authorization is required")
        if not isinstance(competition, str) or not competition.strip():
            raise PermissionError("competition is required for statistics persistence")
        authorized_at = _aware_utc(authorized_at_utc, "authorized_at_utc")
        source = records[0].source
        authorization.authorize(
            source_name=source, competition=competition.strip(),
            purpose="collection", at_utc=authorized_at,
        )
        authorization.authorize(
            source_name=source, competition=competition.strip(),
            purpose="retention", at_utc=authorized_at,
        )
        inserted = reused = 0
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                for record in records:
                    counts = self.record_team_statistics(
                        record, authorization=authorization,
                        competition=competition.strip(),
                        authorized_at_utc=authorized_at,
                    )
                    inserted += counts["observations_new"]
                    reused += counts["observations_reused"]
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return {"observations_new": inserted, "observations_reused": reused}

    def observations_for_fixture(self, fixture_id: str) -> list[dict[str, object]]:
        with self._lock:
            rows = self._db.execute(
                """SELECT * FROM fixture_statistics_observations
                WHERE fixture_id=? ORDER BY team_id, provider_label, retrieved_at_utc, observation_id""",
                (fixture_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["raw_value"] = json.loads(item.pop("raw_value_json"))
            result.append(item)
        return result

    def latest_snapshot_for_fixture(self, fixture_id: str) -> list[dict[str, object]]:
        """Return only the latest coherent retrieval-time snapshot for one fixture."""
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError("fixture_id must be a non-empty string")
        with self._lock:
            latest = self._db.execute(
                "SELECT MAX(retrieved_at_utc) FROM fixture_statistics_observations WHERE fixture_id=?",
                (fixture_id,),
            ).fetchone()[0]
            if latest is None:
                return []
            rows = self._db.execute(
                """SELECT * FROM fixture_statistics_observations
                WHERE fixture_id=? AND retrieved_at_utc=?
                ORDER BY team_id, provider_label, observation_id""",
                (fixture_id, latest),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["raw_value"] = json.loads(item.pop("raw_value_json"))
            result.append(item)
        return result

    def observation_count(self) -> int:
        with self._lock:
            return int(self._db.execute(
                "SELECT COUNT(*) FROM fixture_statistics_observations"
            ).fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._db.close()


def import_fixture_statistics(
    client: ApiFootballClient,
    store: FixtureStatisticsStore,
    fixture_ids: Sequence[int],
    *,
    max_fixtures: int = 50,
    include_halves: bool = False,
    authorization: ProviderAuthorization | None = None,
    competition_by_fixture: Mapping[int, str] | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> dict[str, int]:
    """Import a bounded fixture batch only within reviewed provider rights."""
    if not isinstance(fixture_ids, Sequence) or isinstance(fixture_ids, (str, bytes, bytearray)):
        raise ValueError("fixture_ids must be a sequence")
    if not fixture_ids:
        raise ValueError("fixture_ids must not be empty")
    if (
        isinstance(max_fixtures, bool)
        or not isinstance(max_fixtures, int)
        or not 1 <= max_fixtures <= MAX_STATISTICS_BATCH_SIZE
    ):
        raise ValueError(
            f"max_fixtures must be between 1 and {MAX_STATISTICS_BATCH_SIZE}"
        )
    if len(fixture_ids) > max_fixtures:
        raise ValueError("fixture_ids exceeds the configured batch limit")
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value <= 0
        for value in fixture_ids
    ):
        raise ValueError("fixture_ids must contain positive integers")
    if len(set(fixture_ids)) != len(fixture_ids):
        raise ValueError("fixture_ids must be unique")
    if not isinstance(include_halves, bool):
        raise ValueError("include_halves must be a boolean")
    if not isinstance(authorization, ProviderAuthorization):
        raise PermissionError("provider rights authorization is required")
    if not isinstance(competition_by_fixture, Mapping):
        raise PermissionError("competition mapping is required for provider rights checks")
    checked_at = clock()
    if not isinstance(checked_at, datetime) or checked_at.tzinfo is None or checked_at.utcoffset() is None:
        raise ValueError("clock must return a timezone-aware datetime")
    checked_at = checked_at.astimezone(timezone.utc)
    for fixture_id in fixture_ids:
        competition = competition_by_fixture.get(fixture_id)
        if not isinstance(competition, str) or not competition.strip():
            raise PermissionError(f"fixture {fixture_id} has no competition rights scope")
        authorization.authorize(
            source_name="api-football", competition=competition.strip(),
            purpose="collection", at_utc=checked_at,
        )
        authorization.authorize(
            source_name="api-football", competition=competition.strip(),
            purpose="retention", at_utc=checked_at,
        )
    inserted = reused = without_stats = partial = requests = 0
    last_observed_at = checked_at
    for fixture_id in fixture_ids:
        request_at = clock()
        if not isinstance(request_at, datetime) or request_at.tzinfo is None or request_at.utcoffset() is None:
            raise ValueError("clock must return a timezone-aware datetime")
        request_at = request_at.astimezone(timezone.utc)
        if request_at < last_observed_at:
            raise ValueError("request clock cannot move backwards")
        authorization.authorize(
            source_name="api-football", competition=competition_by_fixture[fixture_id].strip(),
            purpose="collection", at_utc=request_at,
        )
        response = client.fetch_fixture_statistics(fixture_id, include_halves=include_halves)
        requests += 1
        fetched_at = clock()
        if not isinstance(fetched_at, datetime) or fetched_at.tzinfo is None or fetched_at.utcoffset() is None:
            raise ValueError("clock must return a timezone-aware datetime")
        fetched_at = fetched_at.astimezone(timezone.utc)
        if fetched_at < request_at:
            raise ValueError("fetch clock cannot move backwards")
        last_observed_at = fetched_at
        authorization.authorize(
            source_name="api-football", competition=competition_by_fixture[fixture_id].strip(),
            purpose="retention", at_utc=fetched_at,
        )
        records = fixture_statistics_to_records(
            fixture_id, response,
            retrieved_at_utc=fetched_at,
        )
        if not records:
            without_stats += 1
            continue
        if len(records) != 2:
            partial += 1
        counts = store.record_team_statistics_batch(
            records, authorization=authorization,
            competition=competition_by_fixture[fixture_id].strip(),
            authorized_at_utc=fetched_at,
        )
        inserted += counts["observations_new"]
        reused += counts["observations_reused"]
    return {
        "fixtures_requested": len(fixture_ids),
        "provider_requests": requests,
        "fixtures_without_statistics": without_stats,
        "partial_team_responses": partial,
        "observations_new": inserted,
        "observations_reused": reused,
    }
