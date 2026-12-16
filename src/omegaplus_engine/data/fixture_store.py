"""Append-only SQLite persistence for canonical fixture source observations.

This is a persistence boundary, not a network provider. Provider adapters must
normalize source payloads and preserve provenance before records reach this store.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any, Iterable, Mapping
from zoneinfo import ZoneInfo

_STATUSES = {"scheduled", "live", "completed", "postponed", "cancelled", "abandoned"}
_LAGOS = ZoneInfo("Africa/Lagos")
def _required_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _utc_timestamp(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _entity(value: Any, field: str, *, country: bool = False) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{field} must be an object")
    result = {
        "id": _required_text(value.get("id"), f"{field}.id"),
        "name": _required_text(value.get("name"), f"{field}.name"),
    }
    if country and value.get("country") is not None:
        result["country"] = _required_text(value["country"], f"{field}.country")
    return result


def _score(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field} must be a non-negative integer")
    return value


def _normalise_record(
    record: Mapping[str, Any], trusted_source_ids: frozenset[str]
) -> dict[str, Any]:
    if not isinstance(record, Mapping):
        raise ValueError("fixture record must be an object")
    fixture_id = _required_text(record.get("fixture_id"), "fixture_id")
    kickoff = _utc_timestamp(record.get("kickoff_utc"), "kickoff_utc")
    status = _required_text(record.get("status"), "status")
    if status not in _STATUSES:
        raise ValueError(f"unsupported fixture status: {status}")
    season = _required_text(record.get("season"), "season")
    competition = _entity(record.get("competition"), "competition", country=True)
    home = _entity(record.get("home_team"), "home_team")
    away = _entity(record.get("away_team"), "away_team")
    if home["id"] == away["id"]:
        raise ValueError("home_team and away_team must have different canonical IDs")

    source = record.get("source")
    if not isinstance(source, Mapping):
        raise ValueError("source must be an object")
    source_id = _required_text(source.get("source_id"), "source.source_id")
    provider = _required_text(source.get("provider"), "source.provider")
    record_id = _required_text(source.get("record_id"), "source.record_id")
    fingerprint = _required_text(source.get("fingerprint"), "source.fingerprint")
    retrieved = _utc_timestamp(source.get("retrieved_at_utc"), "source.retrieved_at_utc")

    verified = record.get("verified", False)
    if type(verified) is not bool:
        raise ValueError("verified must be a boolean")
    if verified and source_id not in trusted_source_ids:
        raise ValueError(f"source {source_id!r} is not trusted to assert verified records")

    result: dict[str, Any] = {
        "fixture_id": fixture_id,
        "kickoff_utc": kickoff,
        "status": status,
        "season": season,
        "competition": competition,
        "home_team": home,
        "away_team": away,
        "source": {
            "source_id": source_id,
            "provider": provider,
            "record_id": record_id,
            "fingerprint": fingerprint,
            "retrieved_at_utc": retrieved,
        },
        "verified": verified,
    }
    for key in ("home_goals", "away_goals"):
        if key in record and record[key] is not None:
            result[key] = _score(record[key], key)
    if status == "completed" and ("home_goals" not in result or "away_goals" not in result):
        raise ValueError("completed fixtures require both full-time scores")
    if ("home_goals" in result) != ("away_goals" in result):
        raise ValueError("home_goals and away_goals must be supplied together")
    return result


def _canonical_json(value: Mapping[str, Any]) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _identity_key(record: Mapping[str, Any]) -> str:
    identity = {
        "competition_id": record["competition"]["id"],
        "kickoff_utc": record["kickoff_utc"],
        "home_team_id": record["home_team"]["id"],
        "away_team_id": record["away_team"]["id"],
    }
    return hashlib.sha256(_canonical_json(identity).encode("utf-8")).hexdigest()


def _source_signature(record: Mapping[str, Any]) -> str:
    """Fingerprint the canonical match facts used to detect cross-source disagreement."""
    signature = {
        "competition_id": record["competition"]["id"],
        "kickoff_utc": record["kickoff_utc"],
        "season": record["season"],
        "home_team_id": record["home_team"]["id"],
        "away_team_id": record["away_team"]["id"],
        "status": record["status"],
        "home_goals": record.get("home_goals"),
        "away_goals": record.get("away_goals"),
    }
    return _canonical_json(signature)


def _observation_id(record: Mapping[str, Any]) -> str:
    return "fixture_obs_" + hashlib.sha256(_canonical_json(record).encode("utf-8")).hexdigest()


class FixtureStore:
    """Persist immutable provider observations and expose conflict-aware reads.

    A source may assert `verified=True` only when its source_id is explicitly
    included in `trusted_source_ids`. This setting is an operator-controlled
    allowlist; schema validation alone never confers trust.
    """

    def __init__(
        self,
        database: str | Path = ":memory:",
        *,
        trusted_source_ids: Iterable[str] = (),
    ) -> None:
        self._trusted_source_ids = frozenset(
            _required_text(item, "trusted_source_id") for item in trusted_source_ids
        )
        self._connection = sqlite3.connect(
            str(database), check_same_thread=False, isolation_level=None
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._lock = threading.RLock()
        self._initialize()

    def _initialize(self) -> None:
        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS fixture_observations (
                observation_id TEXT PRIMARY KEY,
                fixture_id TEXT NOT NULL,
                identity_key TEXT NOT NULL,
                source_id TEXT NOT NULL,
                source_record_id TEXT NOT NULL,
                source_fingerprint TEXT NOT NULL,
                retrieved_at_utc TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                verified INTEGER NOT NULL CHECK(verified IN (0, 1)),
                UNIQUE(source_id, source_record_id, source_fingerprint, retrieved_at_utc)
            );
            CREATE INDEX IF NOT EXISTS idx_fixture_observations_latest
                ON fixture_observations(source_id, source_record_id, retrieved_at_utc);
            CREATE INDEX IF NOT EXISTS idx_fixture_observations_identity
                ON fixture_observations(identity_key, fixture_id);
            CREATE TRIGGER IF NOT EXISTS fixture_observations_no_update
                BEFORE UPDATE ON fixture_observations
                BEGIN SELECT RAISE(ABORT, 'fixture observations are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_observations_no_delete
                BEFORE DELETE ON fixture_observations
                BEGIN SELECT RAISE(ABORT, 'fixture observations are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def record_observations(self, records: Iterable[Mapping[str, Any]]) -> tuple[str, ...]:
        """Atomically append observations; identical retries are idempotent."""
        normalized = [
            _normalise_record(item, self._trusted_source_ids) for item in records
        ]
        if not normalized:
            raise ValueError("at least one fixture observation is required")
        source_keys = [
            (
                item["source"]["source_id"],
                item["source"]["record_id"],
                item["source"]["fingerprint"],
            )
            for item in normalized
        ]
        if len(source_keys) != len(set(source_keys)):
            raise ValueError("duplicate source observation in import batch")

        ids = tuple(_observation_id(item) for item in normalized)
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                for record, observation_id in zip(normalized, ids):
                    source = record["source"]
                    payload = _canonical_json(record)
                    existing = self._connection.execute(
                        "SELECT observation_id, payload_json FROM fixture_observations "
                        "WHERE source_id = ? AND source_record_id = ? AND source_fingerprint = ?",
                        (source["source_id"], source["record_id"], source["fingerprint"]),
                    ).fetchall()
                    content_record = json.loads(payload)
                    content_record["source"] = dict(content_record["source"])
                    content_record["source"].pop("retrieved_at_utc", None)
                    content_payload = _canonical_json(content_record)
                    if existing:
                        for prior in existing:
                            prior_content = json.loads(prior["payload_json"])
                            prior_content["source"] = dict(prior_content["source"])
                            prior_content["source"].pop("retrieved_at_utc", None)
                            if _canonical_json(prior_content) != content_payload:
                                raise ValueError(
                                    "source fingerprint collision: same source record and "
                                    "fingerprint "
                                    "produced different canonical content"
                                )
                        if any(prior["payload_json"] == payload for prior in existing):
                            continue
                    self._connection.execute(
                        "INSERT INTO fixture_observations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            observation_id,
                            record["fixture_id"],
                            _identity_key(record),
                            source["source_id"],
                            source["record_id"],
                            source["fingerprint"],
                            source["retrieved_at_utc"],
                            payload,
                            int(record["verified"]),
                        ),
                    )
                self._connection.execute("COMMIT")
                return ids
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def list_latest(
        self,
        *,
        date_wat: str | None = None,
        status: str | None = None,
        include_identity_conflicts: bool = False,
        include_source_conflicts: bool = False,
    ) -> list[dict[str, Any]]:
        """Return latest observation per fixture/source, excluding identity conflicts by default."""
        if date_wat is not None:
            try:
                parsed_date = date.fromisoformat(date_wat)
            except ValueError as exc:
                raise ValueError("date_wat must be an ISO calendar date") from exc
            if parsed_date.isoformat() != date_wat:
                raise ValueError("date_wat must use YYYY-MM-DD format")
        if status is not None and status not in _STATUSES:
            raise ValueError(f"unsupported fixture status: {status}")
        query = """
            SELECT o.* FROM fixture_observations o
            WHERE o.rowid = (
                SELECT o2.rowid FROM fixture_observations o2
                WHERE o2.source_id = o.source_id
                AND o2.source_record_id = o.source_record_id
                ORDER BY o2.retrieved_at_utc DESC, o2.rowid DESC LIMIT 1
            )
            ORDER BY o.retrieved_at_utc DESC, o.fixture_id, o.source_id
        """
        with self._lock:
            rows = self._connection.execute(query).fetchall()
            conflict_rows = self._connection.execute("""
                WITH latest AS (
                    SELECT o.* FROM fixture_observations o
                    WHERE o.rowid = (
                        SELECT o2.rowid FROM fixture_observations o2
                        WHERE o2.source_id = o.source_id
                        AND o2.source_record_id = o.source_record_id
                        ORDER BY o2.retrieved_at_utc DESC, o2.rowid DESC LIMIT 1
                    )
                )
                SELECT identity_key FROM latest
                GROUP BY identity_key HAVING COUNT(DISTINCT fixture_id) > 1
            """).fetchall()
        conflicts = {row["identity_key"] for row in conflict_rows}
        decoded = [(row, json.loads(row["payload_json"])) for row in rows]
        signatures: dict[str, set[str]] = {}
        for row, payload in decoded:
            signatures.setdefault(payload["fixture_id"], set()).add(_source_signature(payload))
        source_conflicts = {
            fixture_id for fixture_id, values in signatures.items() if len(values) > 1
        }
        result = []
        for row, payload in decoded:
            identity_conflict = row["identity_key"] in conflicts
            source_conflict = payload["fixture_id"] in source_conflicts
            if identity_conflict and not include_identity_conflicts:
                continue
            if source_conflict and not include_source_conflicts:
                continue
            if date_wat is not None:
                local_date = datetime.fromisoformat(
                    payload["kickoff_utc"].replace("Z", "+00:00")
                ).astimezone(_LAGOS).date().isoformat()
                if local_date != date_wat:
                    continue
            if status is not None and payload["status"] != status:
                continue
            result.append({
                "observation_id": row["observation_id"],
                "identity_conflict": identity_conflict,
                "source_conflict": source_conflict,
                **payload,
            })
        return result

    def get_history(self, fixture_id: str) -> list[dict[str, Any]]:
        """Return every immutable source observation for a canonical fixture ID."""
        fixture_id = _required_text(fixture_id, "fixture_id")
        with self._lock:
            rows = self._connection.execute(
                "SELECT observation_id, payload_json FROM fixture_observations "
                "WHERE fixture_id = ? ORDER BY retrieved_at_utc, rowid",
                (fixture_id,),
            ).fetchall()
        return [
            {"observation_id": row["observation_id"], **json.loads(row["payload_json"])}
            for row in rows
        ]

    def summary(self) -> dict[str, int]:
        """Return counts without treating unverified records as verified."""
        with self._lock:
            rows = self._connection.execute("""
                SELECT COUNT(*) AS observations,
                       COUNT(DISTINCT fixture_id) AS fixtures,
                       SUM(verified) AS verified_observations
                FROM fixture_observations
            """).fetchone()
            current_rows = self._connection.execute("""
                SELECT o.* FROM fixture_observations o
                WHERE o.rowid = (
                    SELECT o2.rowid FROM fixture_observations o2
                    WHERE o2.source_id = o.source_id
                    AND o2.source_record_id = o.source_record_id
                    ORDER BY o2.retrieved_at_utc DESC, o2.rowid DESC LIMIT 1
                )
            """).fetchall()
        identity_groups: dict[str, set[str]] = {}
        source_signatures: dict[str, set[str]] = {}
        for row in current_rows:
            payload = json.loads(row["payload_json"])
            identity_groups.setdefault(row["identity_key"], set()).add(payload["fixture_id"])
            source_signatures.setdefault(payload["fixture_id"], set()).add(
                _source_signature(payload)
            )
        conflicts = sum(len(fixture_ids) > 1 for fixture_ids in identity_groups.values())
        source_conflicts = sum(len(values) > 1 for values in source_signatures.values())
        return {
            "observations": rows["observations"],
            "fixtures": rows["fixtures"],
            "verified_observations": rows["verified_observations"] or 0,
            "unverified_observations": rows["observations"] - (rows["verified_observations"] or 0),
            "identity_conflict_groups": conflicts,
            "source_conflict_fixtures": source_conflicts,
        }
