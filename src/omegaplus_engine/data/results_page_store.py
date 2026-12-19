"""Single-database transaction boundary for completed-results page ingestion.

This module is deliberately independent of the legacy worker until its migration
and recovery tests are complete. It provides the durable primitives needed to
atomically commit page receipts, observations, cursor movement and lease fencing.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
from contextlib import closing
from typing import Iterable, Mapping

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.match_store import _fingerprint as _canonical_fingerprint, _payload as _canonical_payload


PROVIDER_ID = "api-football-results-backfill"


def _stamp(value: datetime) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat()


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


def _digest(value: object) -> str:
    return "sha256:" + hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


class ResultsPageStore:
    """Atomic page receipts, result observations, cursor and fenced leases."""

    def __init__(self, database: str | Path, *, lease_seconds: int = 180) -> None:
        if str(database) == ":memory:":
            raise ValueError("results page store requires durable file-backed SQLite")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds < 30:
            raise ValueError("lease_seconds must be an integer of at least 30")
        self.path = str(database)
        self.lease_seconds = lease_seconds
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS results_page_cursor (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    start_date TEXT NOT NULL,
                    end_date TEXT NOT NULL,
                    current_date TEXT NOT NULL,
                    current_page INTEGER NOT NULL CHECK(current_page > 0),
                    completed INTEGER NOT NULL CHECK(completed IN (0,1)),
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS results_page_receipts (
                    receipt_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider_id TEXT NOT NULL,
                    requested_date TEXT NOT NULL,
                    page INTEGER NOT NULL CHECK(page > 0),
                    payload_digest TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    UNIQUE(provider_id, requested_date, page, payload_digest)
                );
                CREATE TABLE IF NOT EXISTS results_page_observations (
                    observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fixture_id TEXT NOT NULL,
                    kickoff_utc TEXT NOT NULL,
                    competition TEXT NOT NULL,
                    home_team TEXT NOT NULL,
                    away_team TEXT NOT NULL,
                    home_goals INTEGER NOT NULL CHECK(home_goals >= 0),
                    away_goals INTEGER NOT NULL CHECK(away_goals >= 0),
                    source TEXT NOT NULL,
                    retrieved_at_utc TEXT NOT NULL,
                    result_fingerprint TEXT NOT NULL,
                    page_receipt_id INTEGER NOT NULL REFERENCES results_page_receipts(receipt_id),
                    UNIQUE(fixture_id, result_fingerprint)
                );
                CREATE INDEX IF NOT EXISTS idx_results_page_obs_fixture
                    ON results_page_observations(fixture_id, retrieved_at_utc);
                CREATE TABLE IF NOT EXISTS results_page_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    requested_date TEXT NOT NULL,
                    page INTEGER NOT NULL,
                    payload_digest TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    newly_recorded INTEGER NOT NULL,
                    replayed INTEGER NOT NULL,
                    corrected INTEGER NOT NULL,
                    skipped INTEGER NOT NULL,
                    occurred_at TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS results_page_events_no_update
                    BEFORE UPDATE ON results_page_events
                    BEGIN SELECT RAISE(ABORT, 'results page events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS results_page_events_no_delete
                    BEFORE DELETE ON results_page_events
                    BEGIN SELECT RAISE(ABORT, 'results page events are append-only'); END;
                CREATE TABLE IF NOT EXISTS results_page_lease (
                    provider_id TEXT PRIMARY KEY,
                    lease_generation INTEGER NOT NULL DEFAULT 0,
                    lease_token TEXT,
                    lease_until TEXT,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS match_observations (
                    observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id TEXT NOT NULL,
                    kickoff_utc TEXT NOT NULL,
                    competition TEXT NOT NULL,
                    home_team TEXT NOT NULL,
                    away_team TEXT NOT NULL,
                    home_goals INTEGER NOT NULL CHECK(home_goals >= 0),
                    away_goals INTEGER NOT NULL CHECK(away_goals >= 0),
                    source TEXT NOT NULL,
                    retrieved_at_utc TEXT NOT NULL,
                    observation_fingerprint TEXT NOT NULL UNIQUE,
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
                CREATE TABLE IF NOT EXISTS results_page_migrations (
                    migration_id TEXT PRIMARY KEY,
                    source_digest TEXT NOT NULL,
                    completed_at TEXT NOT NULL
                );
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def initialize_cursor(self, *, start_date: str, end_date: str, now: datetime) -> None:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
        if start.isoformat() != start_date or end.isoformat() != end_date or start > end:
            raise ValueError("cursor dates must be valid YYYY-MM-DD values with start <= end")
        stamp = _stamp(now)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM results_page_cursor WHERE singleton=1").fetchone()
            if row is None:
                db.execute(
                    """INSERT INTO results_page_cursor
                       (singleton,start_date,end_date,current_date,current_page,completed,updated_at)
                       VALUES (1,?,?,?,1,0,?)""",
                    (start_date, end_date, start_date, stamp),
                )
            elif row["start_date"] != start_date:
                db.rollback()
                raise RuntimeError("configured start date conflicts with durable cursor")
            elif end_date > row["end_date"]:
                db.execute(
                    """UPDATE results_page_cursor
                       SET end_date=?, completed=0, updated_at=? WHERE singleton=1""",
                    (end_date, stamp),
                )
            db.commit()

    def claim_lease(self, *, now: datetime) -> tuple[str, int] | None:
        current = datetime.fromisoformat(_stamp(now))
        stamp = _stamp(current)
        expiry = _stamp(current + timedelta(seconds=self.lease_seconds))
        token = secrets.token_urlsafe(32)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT lease_generation, lease_until FROM results_page_lease WHERE provider_id=?",
                (PROVIDER_ID,),
            ).fetchone()
            if row is not None and row["lease_until"] is not None and row["lease_until"] > stamp:
                db.rollback()
                return None
            generation = (int(row["lease_generation"]) + 1) if row else 1
            db.execute(
                """INSERT INTO results_page_lease
                   (provider_id,lease_generation,lease_token,lease_until,updated_at)
                   VALUES (?,?,?,?,?)
                   ON CONFLICT(provider_id) DO UPDATE SET
                     lease_generation=excluded.lease_generation,
                     lease_token=excluded.lease_token, lease_until=excluded.lease_until,
                     updated_at=excluded.updated_at""",
                (PROVIDER_ID, generation, token, expiry, stamp),
            )
            db.commit()
        return token, generation

    def renew_lease(self, *, token: str, generation: int, now: datetime) -> None:
        current = datetime.fromisoformat(_stamp(now))
        stamp = _stamp(current)
        expiry = _stamp(current + timedelta(seconds=self.lease_seconds))
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute(
                """UPDATE results_page_lease SET lease_until=?,updated_at=?
                   WHERE provider_id=? AND lease_token=? AND lease_generation=?
                     AND lease_until>?""",
                (expiry, stamp, PROVIDER_ID, token, generation, stamp),
            )
            if cur.rowcount != 1:
                db.rollback()
                raise RuntimeError("results page lease is stale or expired")
            db.commit()


    def release_lease(self, *, token: str, generation: int, now: datetime) -> None:
        """Release a completed page worker lease without weakening fencing."""
        stamp = _stamp(now)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute(
                """UPDATE results_page_lease SET lease_until=?,updated_at=?
                   WHERE provider_id=? AND lease_token=? AND lease_generation=?
                     AND lease_until>?""",
                (stamp, stamp, PROVIDER_ID, token, generation, stamp),
            )
            if cur.rowcount != 1:
                db.rollback()
                raise RuntimeError("results page lease is stale or expired")
            db.commit()


    def commit_page(
        self, *, requested_date: str, page: int, pages_total: int,
        normalized_payload: object, observations: Iterable[Mapping[str, object]],
        token: str, generation: int, now: datetime, skipped: int = 0,
        before_cursor_update=None,
    ) -> dict[str, int | str]:
        if date.fromisoformat(requested_date).isoformat() != requested_date:
            raise ValueError("requested_date must use YYYY-MM-DD")
        if (isinstance(page, bool) or not isinstance(page, int) or page < 1
                or isinstance(pages_total, bool) or not isinstance(pages_total, int)
                or pages_total < page):
            raise ValueError("invalid page metadata")
        if isinstance(skipped, bool) or not isinstance(skipped, int) or skipped < 0:
            raise ValueError("skipped must be a non-negative integer")
        stamp = _stamp(now)
        payload_json = _canonical(normalized_payload)
        payload_digest = "sha256:" + hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
        items = list(observations)
        # Validate the complete page before opening the transaction. Do not coerce
        # strings, booleans, naive timestamps, or negative scores into canonical data.
        for index, item in enumerate(items):
            if not isinstance(item, Mapping):
                raise ValueError(f"observation {index} must be a mapping")
            required = ("fixture_id", "kickoff_utc", "competition", "home_team", "away_team",
                        "home_goals", "away_goals", "source", "retrieved_at_utc")
            if any(key not in item for key in required):
                raise ValueError("result observation is missing required fields")
            for field in ("fixture_id", "competition", "home_team", "away_team", "source"):
                value = item[field]
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"observation {index} {field} must be a non-empty string")
            for field in ("home_goals", "away_goals"):
                value = item[field]
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ValueError(f"observation {index} {field} must be a non-negative integer")
            parsed_times = {}
            for field in ("kickoff_utc", "retrieved_at_utc"):
                value = item[field]
                if not isinstance(value, str):
                    raise ValueError(f"observation {index} {field} must be an ISO timestamp")
                try:
                    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                except ValueError as exc:
                    raise ValueError(f"observation {index} {field} is invalid") from exc
                if parsed.tzinfo is None or parsed.utcoffset() is None:
                    raise ValueError(f"observation {index} {field} must be timezone-aware")
                parsed_times[field] = parsed.astimezone(timezone.utc)
            if parsed_times["retrieved_at_utc"] < parsed_times["kickoff_utc"]:
                raise ValueError(f"observation {index} retrieval precedes kickoff")
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            lease = db.execute(
                """SELECT lease_until FROM results_page_lease
                   WHERE provider_id=? AND lease_token=? AND lease_generation=?""",
                (PROVIDER_ID, token, generation),
            ).fetchone()
            if lease is None or lease["lease_until"] is None or lease["lease_until"] <= stamp:
                db.rollback()
                raise RuntimeError("results page lease is stale or expired")
            cursor = db.execute(
                "SELECT * FROM results_page_cursor WHERE singleton=1"
            ).fetchone()
            if cursor is None:
                db.rollback()
                raise RuntimeError("results page cursor is not initialized")

            existing = db.execute(
                """SELECT receipt_id FROM results_page_receipts
                   WHERE provider_id=? AND requested_date=? AND page=? AND payload_digest=?""",
                (PROVIDER_ID, requested_date, page, payload_digest),
            ).fetchone()
            if existing is not None:
                db.execute(
                    """INSERT INTO results_page_events
                       (requested_date,page,payload_digest,event_type,newly_recorded,
                        replayed,corrected,skipped,occurred_at)
                       VALUES (?,?,?,'identical_page_replay',0,1,0,?,?)""",
                    (requested_date, page, payload_digest, skipped, stamp),
                )
                db.commit()
                return {"status": "replayed", "newly_recorded": 0, "replayed": 1,
                        "corrected": 0, "skipped": skipped}

            current_key = (cursor["current_date"], int(cursor["current_page"]))
            requested_key = (requested_date, page)
            if requested_key > current_key:
                db.rollback()
                raise RuntimeError("page is ahead of durable cursor")
            correction = requested_key < current_key
            if correction and requested_key[0] > cursor["end_date"]:
                db.rollback()
                raise RuntimeError("correction page is outside configured cursor range")

            cur = db.execute(
                """INSERT INTO results_page_receipts
                   (provider_id,requested_date,page,payload_digest,payload_json,received_at)
                   VALUES (?,?,?,?,?,?)""",
                (PROVIDER_ID, requested_date, page, payload_digest, payload_json, stamp),
            )
            receipt_id = int(cur.lastrowid)
            newly = corrected = 0
            for item in items:
                required = ("fixture_id", "kickoff_utc", "competition", "home_team",
                            "away_team", "home_goals", "away_goals", "source",
                            "retrieved_at_utc")
                result_content = {key: item[key] for key in required if key != "retrieved_at_utc"}
                fingerprint = _digest(result_content)
                prior = db.execute(
                    """SELECT home_goals,away_goals FROM results_page_observations
                       WHERE fixture_id=? ORDER BY observation_id DESC LIMIT 1""",
                    (str(item["fixture_id"]),),
                ).fetchone()
                inserted = db.execute(
                    """INSERT OR IGNORE INTO results_page_observations
                       (fixture_id,kickoff_utc,competition,home_team,away_team,home_goals,
                        away_goals,source,retrieved_at_utc,result_fingerprint,page_receipt_id)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (item["fixture_id"], item["kickoff_utc"],
                     item["competition"], item["home_team"], item["away_team"],
                     item["home_goals"], item["away_goals"], item["source"],
                     item["retrieved_at_utc"], fingerprint, receipt_id),
                )
                if inserted.rowcount == 1:
                    # The canonical projection is part of this same SQLite transaction.
                    # Its fingerprint and timestamp normalization must remain identical
                    # to CanonicalMatchStore so existing readers need no changes.
                    record = MatchRecord(
                        match_id=item["fixture_id"],
                        kickoff_utc=datetime.fromisoformat(
                            item["kickoff_utc"].replace("Z", "+00:00")
                        ),
                        competition=item["competition"],
                        home_team=item["home_team"],
                        away_team=item["away_team"],
                        home_goals=item["home_goals"],
                        away_goals=item["away_goals"],
                        source=item["source"],
                        retrieved_at_utc=datetime.fromisoformat(
                            item["retrieved_at_utc"].replace("Z", "+00:00")
                        ),
                    )
                    canonical = _canonical_payload(record)
                    canonical_fingerprint = _canonical_fingerprint(canonical)
                    db.execute(
                        """INSERT OR IGNORE INTO match_observations
                           (match_id,kickoff_utc,competition,home_team,away_team,
                            home_goals,away_goals,source,retrieved_at_utc,
                            observation_fingerprint)
                           VALUES (?,?,?,?,?,?,?,?,?,?)""",
                        (
                            canonical["match_id"], canonical["kickoff_utc"],
                            canonical["competition"], canonical["home_team"],
                            canonical["away_team"], canonical["home_goals"],
                            canonical["away_goals"], canonical["source"],
                            canonical["retrieved_at_utc"], canonical_fingerprint,
                        ),
                    )
                    if prior is None:
                        newly += 1
                    elif (int(prior["home_goals"]), int(prior["away_goals"])) != (
                        int(item["home_goals"]), int(item["away_goals"])
                    ):
                        corrected += 1

            if not correction:
                if current_key != requested_key:
                    raise RuntimeError("results page cursor changed during commit")
                if before_cursor_update is not None:
                    before_cursor_update()
                next_date = date.fromisoformat(requested_date)
                next_page = page + 1
                completed = 0
                if page >= pages_total:
                    next_date += timedelta(days=1)
                    next_page = 1
                    completed = int(next_date.isoformat() > cursor["end_date"])
                db.execute(
                    """UPDATE results_page_cursor SET current_date=?,current_page=?,
                       completed=?,updated_at=? WHERE singleton=1""",
                    (next_date.isoformat(), next_page, completed, stamp),
                )
            db.execute(
                """INSERT INTO results_page_events
                   (requested_date,page,payload_digest,event_type,newly_recorded,
                    replayed,corrected,skipped,occurred_at)
                   VALUES (?,?,?,?,?,0,?,?,?)""",
                (requested_date, page, payload_digest,
                 "provider_page_correction" if correction else "page_committed",
                 newly, corrected, skipped, stamp),
            )
            db.commit()
        return {"status": "corrected" if correction else "committed",
                "newly_recorded": newly, "replayed": 0,
                "corrected": corrected, "skipped": skipped}

    def cursor(self) -> dict[str, object]:
        with closing(self._connect()) as db:
            row = db.execute("SELECT * FROM results_page_cursor WHERE singleton=1").fetchone()
        if row is None:
            raise RuntimeError("results page cursor is not initialized")
        return dict(row)
