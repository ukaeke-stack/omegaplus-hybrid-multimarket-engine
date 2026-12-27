"""Supervised, lease-fenced API-Football fixture-statistics backfill worker.

One fixture is requested per scheduler interval by default. Completed statistics
snapshots are never fetched again; empty and partial responses receive durable,
per-fixture retry times. This worker collects observations only and cannot train
or publish prediction models.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import threading
from contextlib import closing
from typing import Callable
from zoneinfo import ZoneInfo

from omegaplus_engine.data.api_football import ApiFootballClient, ApiFootballError
from omegaplus_engine.data.provider_authorization import ProviderAuthorization
from omegaplus_engine.data.provider_authorization import load_provider_authorization
from omegaplus_engine.data.fixture_statistics import (
    FixtureStatisticsStore,
    fixture_statistics_to_records,
)
from omegaplus_engine.data.fixture_statistics_cli import _completed_fixture_ids
from omegaplus_engine.data.match_store import CanonicalMatchStore
from omegaplus_engine.markets.polling import ProviderPollingRegistry
from omegaplus_engine.markets.provider_sources import (
    FailureDisposition,
    classify_provider_failure,
)


PROVIDER_ID = "api-football-statistics"
AUTHORIZED_PROVIDERS = frozenset({PROVIDER_ID})
DEFAULT_INTERVAL_SECONDS = 900
DEFAULT_LEASE_SECONDS = 180
DEFAULT_TIMEZONE = "Africa/Lagos"


@dataclass(frozen=True, slots=True)
class StatisticsWorkerResult:
    status: str
    fixture_id: int | None = None
    observations_new: int = 0
    observations_reused: int = 0
    error_code: str | None = None


class StatisticsBackfillState:
    """Durable per-fixture retry state and append-only worker event history."""

    def __init__(self, database_path: str | Path) -> None:
        if str(database_path) == ":memory:":
            raise ValueError("statistics worker state requires durable file-backed SQLite")
        self.path = str(database_path)
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS statistics_fixture_state (
                    fixture_id INTEGER PRIMARY KEY CHECK(fixture_id > 0),
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL,
                    next_retry_at TEXT,
                    last_error_code TEXT,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS statistics_worker_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fixture_id INTEGER,
                    event_type TEXT NOT NULL,
                    reason_code TEXT NOT NULL,
                    occurred_at TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS statistics_worker_events_no_update
                    BEFORE UPDATE ON statistics_worker_events
                    BEGIN SELECT RAISE(ABORT, 'statistics worker events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS statistics_worker_events_no_delete
                    BEFORE DELETE ON statistics_worker_events
                    BEGIN SELECT RAISE(ABORT, 'statistics worker events are append-only'); END;
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def is_due(self, fixture_id: int, *, now: datetime) -> bool:
        stamp = _utc(now).isoformat()
        with self._connect() as db:
            row = db.execute(
                "SELECT status, next_retry_at FROM statistics_fixture_state WHERE fixture_id=?",
                (fixture_id,),
            ).fetchone()
        if row is None:
            return True
        if row["status"] == "complete":
            return False
        return row["next_retry_at"] is None or row["next_retry_at"] <= stamp

    def record(
        self,
        fixture_id: int,
        *,
        status: str,
        now: datetime,
        retry_after_seconds: int | None = None,
        error_code: str | None = None,
    ) -> None:
        if isinstance(fixture_id, bool) or not isinstance(fixture_id, int) or fixture_id <= 0:
            raise ValueError("fixture_id must be a positive integer")
        if status not in {"complete", "partial", "no_statistics", "failed"}:
            raise ValueError("unsupported statistics fixture state")
        current = _utc(now)
        if retry_after_seconds is not None and (
            isinstance(retry_after_seconds, bool)
            or not isinstance(retry_after_seconds, int)
            or retry_after_seconds < 1
        ):
            raise ValueError("retry_after_seconds must be a positive integer or null")
        next_retry = (
            (current + timedelta(seconds=retry_after_seconds)).isoformat()
            if retry_after_seconds is not None else None
        )
        safe_error = error_code[:100] if isinstance(error_code, str) else None
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO statistics_fixture_state
                   (fixture_id, attempt_count, status, next_retry_at, last_error_code, updated_at)
                   VALUES (?, 1, ?, ?, ?, ?)
                   ON CONFLICT(fixture_id) DO UPDATE SET
                     attempt_count=statistics_fixture_state.attempt_count+1,
                     status=excluded.status,
                     next_retry_at=excluded.next_retry_at,
                     last_error_code=excluded.last_error_code,
                     updated_at=excluded.updated_at""",
                (fixture_id, status, next_retry, safe_error, current.isoformat()),
            )
            db.execute(
                """INSERT INTO statistics_worker_events
                   (fixture_id, event_type, reason_code, occurred_at)
                   VALUES (?, ?, ?, ?)""",
                (fixture_id, status, safe_error or status, current.isoformat()),
            )
            db.commit()

    def events(self, fixture_id: int | None = None) -> list[dict[str, object]]:
        with self._connect() as db:
            if fixture_id is None:
                rows = db.execute(
                    "SELECT * FROM statistics_worker_events ORDER BY event_id"
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM statistics_worker_events WHERE fixture_id=? ORDER BY event_id",
                    (fixture_id,),
                ).fetchall()
        return [dict(row) for row in rows]


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("worker timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


def _fixture_candidates(
    observations: list[dict[str, object]],
    *,
    timezone_name: str,
) -> list[tuple[datetime, int]]:
    zone = ZoneInfo(timezone_name)
    dates: set[date] = set()
    for row in observations:
        kickoff_text = row.get("kickoff_utc")
        if not isinstance(kickoff_text, str):
            continue
        try:
            kickoff = datetime.fromisoformat(kickoff_text.replace("Z", "+00:00"))
        except ValueError:
            continue
        if kickoff.tzinfo is not None and kickoff.utcoffset() is not None:
            dates.add(kickoff.astimezone(zone).date())

    candidates: dict[int, datetime] = {}
    for requested_date in sorted(dates):
        fixture_ids, _ = _completed_fixture_ids(
            observations, requested_date=requested_date, timezone_name=timezone_name
        )
        for fixture_id in fixture_ids:
            matching_rows = [
                row for row in observations
                if row.get("match_id") == f"api-football:{fixture_id}"
                and row.get("source") == "api-football"
            ]
            latest_row = max(
                matching_rows,
                key=lambda row: str(row.get("retrieved_at_utc", "")),
            )
            candidates[fixture_id] = datetime.fromisoformat(
                str(latest_row["kickoff_utc"]).replace("Z", "+00:00")
            )
    return sorted(
        ((kickoff.astimezone(timezone.utc), fixture_id)
         for fixture_id, kickoff in candidates.items()),
        key=lambda item: (item[0], item[1]),
    )


class StatisticsBackfillWorker:
    """Single-host autonomous statistics collector with durable leases."""

    def __init__(
        self,
        *,
        match_database: str | Path,
        statistics_database: str | Path,
        scheduler_database: str | Path,
        interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
        timezone_name: str = DEFAULT_TIMEZONE,
        client_factory: Callable[[], ApiFootballClient] = ApiFootballClient,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        heartbeat_interval_seconds: float = 20.0,
        enabled: bool = False,
        authorization: ProviderAuthorization | None = None,
    ) -> None:
        if any(str(path) == ":memory:" for path in (
            match_database, statistics_database, scheduler_database
        )):
            raise ValueError("worker databases must be durable file-backed SQLite")
        if isinstance(interval_seconds, bool) or not isinstance(interval_seconds, int) or interval_seconds < 1:
            raise ValueError("interval_seconds must be a positive integer")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds < 30:
            raise ValueError("lease_seconds must be at least 30")
        if heartbeat_interval_seconds <= 0 or heartbeat_interval_seconds >= lease_seconds:
            raise ValueError("heartbeat interval must be positive and shorter than the lease")
        ZoneInfo(timezone_name)
        self.match_database = str(match_database)
        self.statistics_database = str(statistics_database)
        self.scheduler_database = str(scheduler_database)
        self.interval_seconds = interval_seconds
        self.lease_seconds = lease_seconds
        self.timezone_name = timezone_name
        self.client_factory = client_factory
        self.clock = clock
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a boolean")
        self.heartbeat_interval_seconds = heartbeat_interval_seconds
        self.enabled = enabled
        self.authorization = authorization
        self.polling = ProviderPollingRegistry(
            self.scheduler_database, lease_seconds=lease_seconds
        )
        self.state = StatisticsBackfillState(self.scheduler_database)

    def _heartbeat_fetch(self, client: ApiFootballClient, fixture_id: int, token: str, competition: str):
        # Revalidate immediately before network I/O; authorization may expire
        # between candidate selection and the request.
        request_at = _utc(self.clock())
        self.authorization.authorize(
            source_name="api-football", competition=competition,
            purpose="collection", at_utc=request_at,
        )
        self.authorization.authorize(
            source_name="api-football", competition=competition,
            purpose="retention", at_utc=request_at,
        )
        stop = threading.Event()
        failures: list[BaseException] = []

        def heartbeat() -> None:
            while not stop.wait(self.heartbeat_interval_seconds):
                try:
                    self.polling.renew(
                        PROVIDER_ID, lease_token=token, now=self.clock()
                    )
                except BaseException as exc:
                    failures.append(exc)
                    stop.set()
                    return

        thread = threading.Thread(
            target=heartbeat, name="omegaplus-statistics-lease-heartbeat", daemon=True
        )
        thread.start()
        response = None
        fetch_error: BaseException | None = None
        try:
            response = client.fetch_fixture_statistics(fixture_id, include_halves=False)
        except BaseException as exc:
            fetch_error = exc
        finally:
            stop.set()
            thread.join()
        if failures:
            raise RuntimeError("statistics worker lease heartbeat failed") from failures[0]
        if fetch_error is not None:
            raise fetch_error
        return response, request_at

    def run_once(self) -> StatisticsWorkerResult:
        if not self.enabled:
            return StatisticsWorkerResult("disabled_by_configuration")
        if not isinstance(self.authorization, ProviderAuthorization):
            return StatisticsWorkerResult("rights_authorization_required")
        now = _utc(self.clock())
        self.polling.register(
            PROVIDER_ID, self.interval_seconds,
            authorized_providers=AUTHORIZED_PROVIDERS, now=now,
        )
        token = self.polling.claim_due(
            PROVIDER_ID, authorized_providers=AUTHORIZED_PROVIDERS, now=now
        )
        if token is None:
            return StatisticsWorkerResult("not_due_or_lease_held")

        match_store = statistics_store = None
        try:
            match_store = CanonicalMatchStore(self.match_database)
            statistics_store = FixtureStatisticsStore(self.statistics_database)
            observations = match_store.all_observations()
            candidates = _fixture_candidates(
                observations, timezone_name=self.timezone_name
            )

            selected: int | None = None
            for _, fixture_id in candidates:
                snapshot = statistics_store.latest_snapshot_for_fixture(
                    f"api-football:{fixture_id}"
                )
                teams = {row["team_id"] for row in snapshot}
                if len(teams) == 2 and all(
                    any(
                        row["team_id"] == team_id
                        and isinstance(row.get("numeric_value"), int)
                        and not isinstance(row.get("numeric_value"), bool)
                        for row in snapshot
                    )
                    for team_id in teams
                ):
                    if self.state.is_due(fixture_id, now=now):
                        self.state.record(fixture_id, status="complete", now=now)
                    continue
                if self.state.is_due(fixture_id, now=now):
                    matching_observations = [
                        row for row in observations
                        if row.get("match_id") == f"api-football:{fixture_id}"
                        and row.get("source") == "api-football"
                    ]
                    match = max(
                        matching_observations,
                        key=lambda row: str(row.get("retrieved_at_utc", "")),
                        default=None,
                    )
                    competition = match.get("competition") if match else None
                    if not isinstance(competition, str) or not competition.strip():
                        raise PermissionError("fixture competition is missing; statistics capture refused")
                    self.authorization.authorize(
                        source_name="api-football",
                        competition=competition,
                        purpose="collection",
                        at_utc=now,
                    )
                    self.authorization.authorize(
                        source_name="api-football",
                        competition=competition,
                        purpose="retention",
                        at_utc=now,
                    )
                    selected = fixture_id
                    break

            if selected is None:
                self.polling.finish(
                    PROVIDER_ID, lease_token=token, success=True, now=_utc(self.clock()),
                    actor="statistics-backfill-worker",
                )
                return StatisticsWorkerResult("idle_no_due_fixtures")

            client = self.client_factory()
            response, request_at = self._heartbeat_fetch(client, selected, token, competition)
            fetched_at = _utc(self.clock())
            if fetched_at < request_at:
                raise ValueError("statistics worker fetch clock cannot move backwards")
            self.authorization.authorize(
                source_name="api-football",
                competition=competition,
                purpose="retention",
                at_utc=fetched_at,
            )
            if not self.polling.owns_active_lease(
                PROVIDER_ID, lease_token=token, now=fetched_at
            ):
                return StatisticsWorkerResult("lease_lost", fixture_id=selected)

            records = fixture_statistics_to_records(
                selected, response, retrieved_at_utc=fetched_at
            )
            if records:
                counts = statistics_store.record_team_statistics_batch(
                    records, authorization=self.authorization,
                    competition=competition, authorized_at_utc=fetched_at,
                )
                inserted = counts["observations_new"]
                reused = counts["observations_reused"]
            else:
                inserted = reused = 0

            complete_response = len(records) == 2 and all(
                any(
                    statistic.metric_code is not None
                    and isinstance(statistic.numeric_value, int)
                    and not isinstance(statistic.numeric_value, bool)
                    for statistic in record.statistics
                )
                for record in records
            )
            if complete_response:
                self.state.record(selected, status="complete", now=fetched_at)
                status = "complete"
            elif any(record.statistics for record in records):
                self.state.record(
                    selected, status="partial", now=fetched_at,
                    retry_after_seconds=86400,
                )
                status = "partial"
            else:
                self.state.record(
                    selected, status="no_statistics", now=fetched_at,
                    retry_after_seconds=7 * 86400,
                )
                status = "no_statistics"

            self.polling.finish(
                PROVIDER_ID, lease_token=token, success=True, now=_utc(self.clock()),
                actor="statistics-backfill-worker",
            )
            return StatisticsWorkerResult(
                status, selected, inserted, reused
            )
        except Exception as exc:
            decision = classify_provider_failure(exc)
            error_code = decision.error_code
            if isinstance(exc, ApiFootballError) and (
                "authentication/permission failed" in str(exc)
            ):
                decision = type(decision)(
                    FailureDisposition.STOP_AND_REVIEW, "api_football_auth_or_plan", False
                )
                error_code = decision.error_code
            current = _utc(self.clock())
            if self.polling.owns_active_lease(
                PROVIDER_ID, lease_token=token, now=current
            ):
                if decision.disposition in (
                    FailureDisposition.QUARANTINE,
                    FailureDisposition.STOP_AND_REVIEW,
                ):
                    self.polling.quarantine(
                        PROVIDER_ID, lease_token=token, reason_code=error_code,
                        actor="statistics-backfill-worker", now=current,
                    )
                else:
                    self.polling.finish(
                        PROVIDER_ID, lease_token=token, success=False, now=current,
                        error_code=error_code, actor="statistics-backfill-worker",
                    )
            return StatisticsWorkerResult(
                "failed", error_code=error_code
            )
        finally:
            if statistics_store is not None:
                statistics_store.close()
            if match_store is not None:
                match_store.close()

    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        stop = stop_event or threading.Event()
        while not stop.is_set():
            result = self.run_once()
            print(json.dumps({
                "service": "omegaplus-statistics-worker",
                "status": result.status,
                "fixture_id": result.fixture_id,
                "observations_new": result.observations_new,
                "observations_reused": result.observations_reused,
                "error_code": result.error_code,
            }, sort_keys=True), flush=True)
            stop.wait(self.interval_seconds)


def main() -> int:
    authorization_path = os.getenv("OMEGAPLUS_STATISTICS_AUTHORIZATION_FILE")
    authorization = (
        load_provider_authorization(authorization_path, expected_source_name="api-football")
        if authorization_path else None
    )
    worker = StatisticsBackfillWorker(
        match_database=os.getenv("OMEGAPLUS_MATCH_DB", "omegaplus-matches.sqlite"),
        statistics_database=os.getenv("OMEGAPLUS_STATISTICS_DB", "omegaplus-statistics.sqlite"),
        scheduler_database=os.getenv("OMEGAPLUS_SCHEDULER_DB", "omegaplus-scheduler.sqlite"),
        interval_seconds=int(os.getenv(
            "OMEGAPLUS_STATISTICS_INTERVAL_SECONDS", str(DEFAULT_INTERVAL_SECONDS)
        )),
        lease_seconds=int(os.getenv("OMEGAPLUS_STATISTICS_LEASE_SECONDS", str(DEFAULT_LEASE_SECONDS))),
        timezone_name=os.getenv("OMEGAPLUS_STATISTICS_TIMEZONE", DEFAULT_TIMEZONE),
        enabled=os.getenv("OMEGAPLUS_API_FOOTBALL_STATISTICS_ENABLED", "false").strip().lower()
        in {"1", "true", "yes"},
        authorization=authorization,
    )
    worker.run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
