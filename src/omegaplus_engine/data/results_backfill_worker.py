"""Lease-fenced, page-at-a-time API-Football completed-results backfill."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from contextlib import closing
import os
import secrets
from pathlib import Path
import sqlite3
import threading
from typing import Callable
from zoneinfo import ZoneInfo

from omegaplus_engine.data.api_football import (
    ApiFootballClient,
    ApiFootballError,
    completed_fixture_to_match_record,
)
from omegaplus_engine.data.match_store import CanonicalMatchStore, _payload as _canonical_payload
from omegaplus_engine.data.results_page_store import ResultsPageStore
from omegaplus_engine.markets.polling import ProviderPollingRegistry
from omegaplus_engine.markets.provider_sources import (
    FailureDisposition,
    classify_provider_failure,
)


PROVIDER_ID = "api-football-results-backfill"
AUTHORIZED_PROVIDERS = frozenset({PROVIDER_ID})
DEFAULT_INTERVAL_SECONDS = 900
DEFAULT_LEASE_SECONDS = 180
DEFAULT_TIMEZONE = "Africa/Lagos"


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("worker timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


def _date(value: str, field: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must use YYYY-MM-DD format") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must use YYYY-MM-DD format")
    return parsed


@dataclass(frozen=True, slots=True)
class ResultsBackfillResult:
    status: str
    requested_date: str | None = None
    page: int | None = None
    pages_total: int | None = None
    completed_results_new: int = 0
    completed_results_reused: int = 0
    non_final_or_unsettled_skipped: int = 0
    error_code: str | None = None


class ResultsBackfillCursor:
    """Durable daily/page cursor with append-only transition events."""

    def __init__(self, database_path: str | Path) -> None:
        if str(database_path) == ":memory:":
            raise ValueError("results backfill cursor requires durable file-backed SQLite")
        self.path = str(database_path)
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS results_backfill_cursor (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    start_date TEXT NOT NULL,
                    end_date TEXT NOT NULL,
                    current_date TEXT NOT NULL,
                    current_page INTEGER NOT NULL CHECK(current_page > 0),
                    completed INTEGER NOT NULL CHECK(completed IN (0,1)),
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS results_backfill_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    requested_date TEXT NOT NULL,
                    page INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    completed_results_new INTEGER NOT NULL,
                    completed_results_reused INTEGER NOT NULL,
                    non_final_or_unsettled_skipped INTEGER NOT NULL,
                    occurred_at TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS results_backfill_events_no_update
                    BEFORE UPDATE ON results_backfill_events
                    BEGIN SELECT RAISE(ABORT, 'results backfill events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS results_backfill_events_no_delete
                    BEFORE DELETE ON results_backfill_events
                    BEGIN SELECT RAISE(ABORT, 'results backfill events are append-only'); END;
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def initialize(self, *, start_date: str, today: date, now: datetime) -> None:
        start = _date(start_date, "start_date")
        if start > today:
            raise ValueError("results backfill start_date cannot be after today")
        stamp = _utc(now).isoformat()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM results_backfill_cursor WHERE singleton=1"
            ).fetchone()
            if row is None:
                db.execute(
                    """INSERT INTO results_backfill_cursor
                       (singleton,start_date,end_date,current_date,current_page,completed,updated_at)
                       VALUES (1,?,?,?,?,0,?)""",
                    (start.isoformat(), today.isoformat(), start.isoformat(), 1, stamp),
                )
            else:
                if row["start_date"] != start.isoformat():
                    db.rollback()
                    raise ValueError("configured results backfill start_date differs from durable cursor")
                if today.isoformat() > row["end_date"]:
                    db.execute(
                        """UPDATE results_backfill_cursor
                           SET end_date=?, completed=0, updated_at=? WHERE singleton=1""",
                        (today.isoformat(), stamp),
                    )
            db.commit()

    def current(self) -> dict[str, object]:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT * FROM results_backfill_cursor WHERE singleton=1"
            ).fetchone()
        if row is None:
            raise RuntimeError("results backfill cursor is not initialized")
        return dict(row)

    def advance(
        self,
        *,
        requested_date: str,
        page: int,
        pages_total: int,
        new_count: int,
        reused_count: int,
        skipped_count: int,
        now: datetime,
    ) -> None:
        if any(
            isinstance(value, bool) or not isinstance(value, int) or value < 0
            for value in (new_count, reused_count, skipped_count)
        ):
            raise ValueError("results page counts must be non-negative integers")
        if (
            isinstance(page, bool) or not isinstance(page, int) or page < 1
            or isinstance(pages_total, bool) or not isinstance(pages_total, int)
            or pages_total < page
        ):
            raise ValueError("page metadata is invalid")
        stamp = _utc(now).isoformat()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT \"current_date\",current_page,end_date,completed "
                "FROM results_backfill_cursor WHERE singleton=1"
            ).fetchone()
            if row is None or row["completed"]:
                db.rollback()
                raise RuntimeError("results backfill cursor is not active")
            if row["current_date"] != requested_date or row["current_page"] != page:
                db.rollback()
                raise RuntimeError("results backfill cursor changed during page processing")
            next_date = date.fromisoformat(requested_date)
            next_page = page + 1
            completed = 0
            if page >= pages_total:
                next_date += timedelta(days=1)
                next_page = 1
                completed = int(next_date.isoformat() > row["end_date"])
            db.execute(
                """UPDATE results_backfill_cursor
                   SET current_date=?,current_page=?,completed=?,updated_at=?
                   WHERE singleton=1""",
                (next_date.isoformat(), next_page, completed, stamp),
            )
            db.execute(
                """INSERT INTO results_backfill_events
                   (requested_date,page,event_type,completed_results_new,
                    completed_results_reused,non_final_or_unsettled_skipped,occurred_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (
                    requested_date, page, "page_imported", new_count,
                    reused_count, skipped_count, stamp,
                ),
            )
            db.commit()

    def events(self) -> list[dict[str, object]]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT * FROM results_backfill_events ORDER BY event_id"
            ).fetchall()
        return [dict(row) for row in rows]


class ResultsBackfillWorker:
    """Fetch one results page per interval and append verified completed scores."""

    def __init__(
        self,
        *,
        match_database: str | Path,
        scheduler_database: str | Path,
        start_date: str,
        interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
        timezone_name: str = DEFAULT_TIMEZONE,
        client_factory: Callable[[], ApiFootballClient] = ApiFootballClient,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        heartbeat_interval_seconds: float = 20.0,
        enabled: bool = False,
    ) -> None:
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a boolean")
        if isinstance(interval_seconds, bool) or not isinstance(interval_seconds, int) or interval_seconds < 1:
            raise ValueError("interval_seconds must be a positive integer")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds < 30:
            raise ValueError("lease_seconds must be at least 30")
        if (
            isinstance(heartbeat_interval_seconds, bool)
            or not isinstance(heartbeat_interval_seconds, (int, float))
            or heartbeat_interval_seconds <= 0
            or heartbeat_interval_seconds >= lease_seconds
        ):
            raise ValueError("heartbeat interval must be positive and shorter than the lease")
        ZoneInfo(timezone_name)
        _date(start_date, "start_date")
        self.match_database = str(match_database)
        self.scheduler_database = str(scheduler_database)
        self.start_date = start_date
        self.interval_seconds = interval_seconds
        self.lease_seconds = lease_seconds
        self.timezone_name = timezone_name
        self.client_factory = client_factory
        self.clock = clock
        self.heartbeat_interval_seconds = float(heartbeat_interval_seconds)
        self.enabled = enabled
        self.worker_instance_id = secrets.token_urlsafe(18)
        self.polling = ProviderPollingRegistry(
            self.scheduler_database, lease_seconds=lease_seconds
        )
        self.cursor = ResultsBackfillCursor(self.scheduler_database)

    def _heartbeat_fetch(self, client: ApiFootballClient, requested_date: str, page: int, token: str):
        """Renew the provider lease while a potentially slow page request is in flight."""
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
            target=heartbeat, name="omegaplus-results-lease-heartbeat", daemon=True
        )
        thread.start()
        response = None
        fetch_error: BaseException | None = None
        try:
            response = client.fetch_completed_fixtures_page(
                requested_date, page=page, timezone_name=self.timezone_name
            )
        except BaseException as exc:
            fetch_error = exc
        finally:
            stop.set()
            thread.join()
        if failures:
            raise RuntimeError("results worker lease heartbeat failed") from failures[0]
        if fetch_error is not None:
            raise fetch_error
        return response

    def _run_once_cycle(self) -> ResultsBackfillResult:
        if not self.enabled:
            return ResultsBackfillResult("disabled_by_configuration")
        now = _utc(self.clock())
        local_today = now.astimezone(ZoneInfo(self.timezone_name)).date()
        self.cursor.initialize(
            start_date=self.start_date, today=local_today, now=now
        )
        self.polling.register(
            PROVIDER_ID, self.interval_seconds,
            authorized_providers=AUTHORIZED_PROVIDERS, now=now,
        )
        token = self.polling.claim_due(
            PROVIDER_ID, authorized_providers=AUTHORIZED_PROVIDERS, now=now
        )
        if token is None:
            return ResultsBackfillResult("not_due_or_lease_held")

        match_store = None
        stage = "cursor_read"
        try:
            cursor = self.cursor.current()
            if cursor["completed"]:
                self.polling.finish(
                    PROVIDER_ID, lease_token=token, success=True, now=_utc(self.clock()),
                    actor="results-backfill-worker",
                )
                return ResultsBackfillResult("backfill_current")

            requested_date = str(cursor["current_date"])
            page = int(cursor["current_page"])
            stage = "provider_fetch"
            client = self.client_factory()
            fixtures, pages_total = self._heartbeat_fetch(
                client, requested_date, page, token
            )
            fetched_at = _utc(self.clock())
            if not self.polling.owns_active_lease(
                PROVIDER_ID, lease_token=token, now=fetched_at
            ):
                return ResultsBackfillResult(
                    "lease_lost", requested_date=requested_date, page=page
                )

            stage = "result_persistence"
            match_store = CanonicalMatchStore(self.match_database)
            new_count = reused_count = skipped_count = 0
            for fixture in fixtures:
                # Renew immediately before each durable write. A large page can
                # take longer to persist than the provider-fetch phase; without
                # per-record renewal, the lease could expire mid-page and a
                # stale worker could continue writing observations.
                self.polling.renew(
                    PROVIDER_ID, lease_token=token, now=_utc(self.clock())
                )
                record = completed_fixture_to_match_record(
                    fixture, retrieved_at_utc=_utc(self.clock())
                )
                if record is None:
                    skipped_count += 1
                    continue
                persisted = match_store.record_observation(record)
                if persisted["status"] == "observation_recorded":
                    new_count += 1
                elif persisted["status"] == "existing_observation_reused":
                    reused_count += 1
                else:
                    raise ApiFootballError("Results store returned an unknown persistence status.")

            if not self.polling.owns_active_lease(
                PROVIDER_ID, lease_token=token, now=_utc(self.clock())
            ):
                return ResultsBackfillResult(
                    "lease_lost", requested_date=requested_date, page=page
                )
            stage = "cursor_advance"
            self.cursor.advance(
                requested_date=requested_date,
                page=page,
                pages_total=pages_total,
                new_count=new_count,
                reused_count=reused_count,
                skipped_count=skipped_count,
                now=_utc(self.clock()),
            )
            # Close the canonical DB handle before releasing the provider lease.
            # Maintenance acquisition treats a live lease as proof of active work.
            if match_store is not None:
                match_store.close()
                match_store = None
            stage = "lease_finish"
            self.polling.finish(
                PROVIDER_ID, lease_token=token, success=True, now=_utc(self.clock()),
                actor="results-backfill-worker",
            )
            return ResultsBackfillResult(
                "page_imported", requested_date, page, pages_total,
                new_count, reused_count, skipped_count,
            )
        except Exception as exc:
            # Never clear the provider lease while this worker still owns a
            # writable canonical-store connection.
            if match_store is not None:
                match_store.close()
                match_store = None
            decision = classify_provider_failure(exc)
            error_code = f"{stage}_{decision.error_code}"[:120]
            if isinstance(exc, RuntimeError):
                safe_runtime_errors = {
                    "results backfill cursor is not active": "cursor_not_active",
                    "results backfill cursor changed during page processing": "cursor_mismatch",
                }
                error_code = f"{stage}_{safe_runtime_errors.get(str(exc), 'runtime_error')}"[:120]
            if isinstance(exc, ApiFootballError):
                message = str(exc).casefold()
                if "authentication/permission failed" in message:
                    decision = type(decision)(
                        FailureDisposition.STOP_AND_REVIEW,
                        "api_football_auth_or_plan",
                        False,
                    )
                    error_code = f"{stage}_{decision.error_code}"[:120]
                elif any(term in message for term in (
                    "malformed", "missing required fields", "inconsistent pagination",
                    "invalid pagination", "unexpected response shape", "invalid json",
                )):
                    decision = type(decision)(
                        FailureDisposition.QUARANTINE,
                        "api_football_response_integrity",
                        False,
                    )
                    error_code = f"{stage}_{decision.error_code}"[:120]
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
                        actor="results-backfill-worker", now=current,
                    )
                else:
                    self.polling.finish(
                        PROVIDER_ID, lease_token=token, success=False, now=current,
                        error_code=error_code, actor="results-backfill-worker",
                    )
            return ResultsBackfillResult(
                "failed", error_code=error_code
            )
        finally:
            if match_store is not None:
                match_store.close()


    def run_once(self) -> ResultsBackfillResult:
        if not self.enabled:
            return ResultsBackfillResult("disabled_by_configuration")
        cycle_token = secrets.token_urlsafe(24)
        if not self.polling.begin_worker_cycle(
            worker_kind="results-backfill",
            worker_instance_id=self.worker_instance_id,
            cycle_token=cycle_token,
            now=_utc(self.clock()),
        ):
            return ResultsBackfillResult("maintenance_requested")
        try:
            return self._run_once_cycle()
        finally:
            self.polling.end_worker_cycle(
                worker_instance_id=self.worker_instance_id,
                cycle_token=cycle_token,
                now=_utc(self.clock()),
            )



class TransactionalResultsBackfillWorker:
    """Transactional results worker retaining provider polling safeguards.

    Page observations and cursor are committed atomically in the results DB.
    Provider rate limits, backoff, quarantine and polling leases remain in the
    existing scheduler DB. Both leases are renewed while a provider request runs.
    """

    def __init__(
        self, *, database: str | Path, scheduler_database: str | Path,
        start_date: str, interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
        timezone_name: str = DEFAULT_TIMEZONE,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
        client_factory: Callable[[], ApiFootballClient] = ApiFootballClient,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        _date(start_date, "start_date")
        ZoneInfo(timezone_name)
        if isinstance(interval_seconds, bool) or not isinstance(interval_seconds, int) or interval_seconds < 1:
            raise ValueError("interval_seconds must be a positive integer")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds < 30:
            raise ValueError("lease_seconds must be at least 30")
        self.database = str(database)
        self.scheduler_database = str(scheduler_database)
        self.start_date = start_date
        self.timezone_name = timezone_name
        self.lease_seconds = lease_seconds
        self.interval_seconds = interval_seconds
        self.client_factory = client_factory
        self.clock = clock
        self.worker_instance_id = secrets.token_urlsafe(18)
        self.store = ResultsPageStore(self.database, lease_seconds=lease_seconds)
        self.polling = ProviderPollingRegistry(
            self.scheduler_database, lease_seconds=lease_seconds
        )

    def _finish_poll(self, token: str, *, success: bool, error_code: str | None = None) -> None:
        self.polling.finish(
            PROVIDER_ID, lease_token=token, success=success,
            now=_utc(self.clock()), error_code=error_code,
            actor="transactional-results-backfill-worker",
        )

    def _run_once_cycle(self) -> ResultsBackfillResult:
        now = _utc(self.clock())
        today = now.astimezone(ZoneInfo(self.timezone_name)).date()
        self.store.initialize_cursor(
            start_date=self.start_date, end_date=today.isoformat(), now=now
        )
        self.polling.register(
            PROVIDER_ID, self.interval_seconds,
            authorized_providers=AUTHORIZED_PROVIDERS, now=now,
        )
        polling_token = self.polling.claim_due(
            PROVIDER_ID, authorized_providers=AUTHORIZED_PROVIDERS, now=now
        )
        if polling_token is None:
            return ResultsBackfillResult("not_due_or_lease_held")

        page_lease = self.store.claim_lease(now=_utc(self.clock()))
        if page_lease is None:
            self._finish_poll(polling_token, success=False, error_code="page_lease_held")
            return ResultsBackfillResult("not_due_or_lease_held")
        token, generation = page_lease
        cursor = self.store.cursor()
        if cursor["completed"]:
            self.store.release_lease(
                token=token, generation=generation, now=_utc(self.clock())
            )
            self._finish_poll(polling_token, success=True)
            return ResultsBackfillResult("backfill_current")

        requested_date = str(cursor["current_date"])
        page = int(cursor["current_page"])
        stop = threading.Event()
        failures: list[BaseException] = []

        def heartbeat() -> None:
            interval = max(1.0, min(20.0, self.lease_seconds / 3))
            while not stop.wait(interval):
                try:
                    current = _utc(self.clock())
                    self.store.renew_lease(
                        token=token, generation=generation, now=current
                    )
                    self.polling.renew(
                        PROVIDER_ID, lease_token=polling_token, now=current
                    )
                except BaseException as exc:
                    failures.append(exc)
                    stop.set()
                    return

        thread = threading.Thread(
            target=heartbeat, name="omegaplus-transactional-results-heartbeat",
            daemon=True,
        )
        thread.start()
        fetch_error: BaseException | None = None
        response = None
        try:
            response = self.client_factory().fetch_completed_fixtures_page(
                requested_date, page=page, timezone_name=self.timezone_name
            )
        except BaseException as exc:
            fetch_error = exc
        finally:
            stop.set()
            thread.join()

        if failures:
            error_code = "provider_lease_heartbeat_failed"
            try:
                self._finish_poll(polling_token, success=False, error_code=error_code)
            except RuntimeError:
                pass
            return ResultsBackfillResult(
                "lease_lost", requested_date=requested_date, page=page,
                error_code=error_code,
            )
        if fetch_error is not None:
            decision = classify_provider_failure(fetch_error)
            error_code = decision.error_code
            if isinstance(fetch_error, ApiFootballError):
                message = str(fetch_error).casefold()
                if "authentication/permission failed" in message:
                    decision = type(decision)(
                        FailureDisposition.STOP_AND_REVIEW,
                        "api_football_auth_or_plan", False,
                    )
                    error_code = decision.error_code
                elif any(term in message for term in (
                    "malformed", "missing required fields", "inconsistent pagination",
                    "invalid pagination", "unexpected response shape", "invalid json",
                )):
                    decision = type(decision)(
                        FailureDisposition.QUARANTINE,
                        "api_football_response_integrity", False,
                    )
                    error_code = decision.error_code
            try:
                if decision.disposition in (
                    FailureDisposition.QUARANTINE, FailureDisposition.STOP_AND_REVIEW
                ):
                    self.polling.quarantine(
                        PROVIDER_ID, lease_token=polling_token,
                        reason_code=error_code,
                        actor="transactional-results-backfill-worker",
                        now=_utc(self.clock()),
                    )
                else:
                    self._finish_poll(
                        polling_token, success=False, error_code=error_code
                    )
            except RuntimeError:
                pass
            return ResultsBackfillResult(
                "failed", requested_date, page, error_code=error_code
            )

        fetched_at = _utc(self.clock())
        if not self.polling.owns_active_lease(
            PROVIDER_ID, lease_token=polling_token, now=fetched_at
        ):
            return ResultsBackfillResult(
                "lease_lost", requested_date=requested_date, page=page,
                error_code="provider_polling_lease_lost",
            )
        fixtures, pages_total = response
        observations = []
        skipped = 0
        try:
            for fixture in fixtures:
                record = completed_fixture_to_match_record(
                    fixture, retrieved_at_utc=_utc(self.clock())
                )
                if record is None:
                    skipped += 1
                    continue
                payload = _canonical_payload(record)
                observations.append({
                    "fixture_id": payload["match_id"],
                    "kickoff_utc": payload["kickoff_utc"],
                    "competition": payload["competition"],
                    "home_team": payload["home_team"],
                    "away_team": payload["away_team"],
                    "home_goals": payload["home_goals"],
                    "away_goals": payload["away_goals"],
                    "source": payload["source"],
                    "retrieved_at_utc": payload["retrieved_at_utc"],
                })
            current = _utc(self.clock())
            self.store.renew_lease(
                token=token, generation=generation, now=current
            )
            if not self.polling.owns_active_lease(
                PROVIDER_ID, lease_token=polling_token, now=current
            ):
                raise RuntimeError("provider polling lease lost before page commit")
            result = self.store.commit_page(
                requested_date=requested_date, page=page,
                pages_total=pages_total,
                normalized_payload={"fixtures": fixtures},
                observations=observations, token=token,
                generation=generation, now=_utc(self.clock()), skipped=skipped,
            )
            status = str(result["status"])
            if status in {"committed", "corrected", "replayed"}:
                # The result transaction is authoritative. If scheduler lease
                # acknowledgement fails, its lease expires and cursor recovery
                # resumes from the already-advanced transactional cursor.
                try:
                    self._finish_poll(polling_token, success=True)
                except RuntimeError:
                    pass
                try:
                    self.store.release_lease(
                        token=token, generation=generation, now=_utc(self.clock())
                    )
                except RuntimeError:
                    pass
            return ResultsBackfillResult(
                "page_imported" if status in {"committed", "corrected", "replayed"} else status,
                requested_date, page, pages_total,
                int(result["newly_recorded"]), int(result["replayed"]), skipped,
            )
        except Exception as exc:
            decision = classify_provider_failure(exc)
            error_code = decision.error_code
            try:
                if decision.disposition in (
                    FailureDisposition.QUARANTINE, FailureDisposition.STOP_AND_REVIEW
                ):
                    self.polling.quarantine(
                        PROVIDER_ID, lease_token=polling_token,
                        reason_code=error_code,
                        actor="transactional-results-backfill-worker",
                        now=_utc(self.clock()),
                    )
                else:
                    self._finish_poll(
                        polling_token, success=False, error_code=error_code
                    )
            except RuntimeError:
                pass
            return ResultsBackfillResult(
                "failed", requested_date, page,
                error_code=f"transactional_page_{error_code}"[:120],
            )


    def run_once(self) -> ResultsBackfillResult:
        cycle_token = secrets.token_urlsafe(24)
        if not self.polling.begin_worker_cycle(
            worker_kind="transactional-results-backfill",
            worker_instance_id=self.worker_instance_id,
            cycle_token=cycle_token,
            now=_utc(self.clock()),
        ):
            return ResultsBackfillResult("maintenance_requested")
        try:
            return self._run_once_cycle()
        finally:
            self.polling.end_worker_cycle(
                worker_instance_id=self.worker_instance_id,
                cycle_token=cycle_token,
                now=_utc(self.clock()),
            )

def main() -> int:
    start_date = os.getenv("OMEGAPLUS_RESULTS_BACKFILL_START_DATE", "").strip()
    enabled = (
        os.getenv("OMEGAPLUS_API_FOOTBALL_RESULTS_BACKFILL_ENABLED", "false")
        .strip().lower() in {"1", "true", "yes"}
    )
    if enabled and not start_date:
        raise SystemExit(
            "OMEGAPLUS_RESULTS_BACKFILL_START_DATE is required when results backfill is enabled."
        )
    if not start_date:
        start_date = datetime.now(timezone.utc).date().isoformat()
    transactional_enabled = (
        os.getenv("OMEGAPLUS_RESULTS_PAGE_STORE_ENABLED", "false")
        .strip().lower() in {"1", "true", "yes"}
    )
    timezone_name = os.getenv("OMEGAPLUS_RESULTS_BACKFILL_TIMEZONE", DEFAULT_TIMEZONE)
    lease_seconds = int(os.getenv(
        "OMEGAPLUS_RESULTS_BACKFILL_LEASE_SECONDS", str(DEFAULT_LEASE_SECONDS)
    ))
    if transactional_enabled:
        if not enabled:
            raise SystemExit(
                "Transactional results page store requires "
                "OMEGAPLUS_API_FOOTBALL_RESULTS_BACKFILL_ENABLED=true."
            )
        worker = TransactionalResultsBackfillWorker(
            database=os.getenv("OMEGAPLUS_MATCH_DB", "omegaplus-matches.sqlite"),
            scheduler_database=os.getenv(
                "OMEGAPLUS_SCHEDULER_DB", "omegaplus-scheduler.sqlite"
            ),
            start_date=start_date,
            interval_seconds=int(os.getenv(
                "OMEGAPLUS_RESULTS_BACKFILL_INTERVAL_SECONDS",
                str(DEFAULT_INTERVAL_SECONDS),
            )),
            timezone_name=timezone_name,
            lease_seconds=lease_seconds,
        )
    else:
        worker = ResultsBackfillWorker(
            match_database=os.getenv("OMEGAPLUS_MATCH_DB", "omegaplus-matches.sqlite"),
            scheduler_database=os.getenv("OMEGAPLUS_SCHEDULER_DB", "omegaplus-scheduler.sqlite"),
            start_date=start_date,
            interval_seconds=int(os.getenv(
                "OMEGAPLUS_RESULTS_BACKFILL_INTERVAL_SECONDS", str(DEFAULT_INTERVAL_SECONDS)
            )),
            lease_seconds=lease_seconds,
            timezone_name=timezone_name,
            enabled=enabled,
        )
    import time
    while True:
        result = worker.run_once()
        print(json.dumps({
            "service": "omegaplus-results-backfill-worker",
            "status": result.status,
            "requested_date": result.requested_date,
            "page": result.page,
            "pages_total": result.pages_total,
            "completed_results_new": result.completed_results_new,
            "completed_results_reused": result.completed_results_reused,
            "non_final_or_unsettled_skipped": result.non_final_or_unsettled_skipped,
            "error_code": result.error_code,
        }, sort_keys=True), flush=True)
        time.sleep(worker.interval_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
