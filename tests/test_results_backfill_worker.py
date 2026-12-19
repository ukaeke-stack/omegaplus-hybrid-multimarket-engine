from datetime import datetime, timedelta, timezone
import time

import pytest

from omegaplus_engine.data.match_store import CanonicalMatchStore
from omegaplus_engine.data.results_backfill_worker import ResultsBackfillWorker


START = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)


class Clock:
    def __init__(self, value=START):
        self.value = value

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += timedelta(seconds=seconds)


def fixture(fixture_id, *, status="FT", kickoff="2026-12-18T16:00:00+00:00"):
    return {
        "fixture": {
            "id": fixture_id,
            "date": kickoff,
            "status": {"short": status},
        },
        "league": {"name": "Example League"},
        "teams": {
            "home": {"name": "Home FC"},
            "away": {"name": "Away FC"},
        },
        "goals": {"home": 2, "away": 1},
    }


class FakeClient:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def fetch_completed_fixtures_page(self, requested_date, *, page, timezone_name):
        self.calls.append((requested_date, page, timezone_name))
        fixtures, total = self.pages[(requested_date, page)]
        return fixtures, total


def make_worker(
    tmp_path, client, clock, *, enabled=True, start_date="2026-12-19",
    heartbeat_interval_seconds=20.0,
):
    match_db = tmp_path / "matches.sqlite"
    scheduler_db = tmp_path / "scheduler.sqlite"
    worker = ResultsBackfillWorker(
        match_database=match_db,
        scheduler_database=scheduler_db,
        start_date=start_date,
        interval_seconds=1,
        lease_seconds=60,
        timezone_name="Africa/Lagos",
        client_factory=lambda: client,
        clock=clock,
        heartbeat_interval_seconds=heartbeat_interval_seconds,
        enabled=enabled,
    )
    return worker, match_db, scheduler_db


def test_results_worker_imports_one_page_and_advances_durable_cursor(tmp_path):
    clock = Clock()
    client = FakeClient({
        ("2026-12-19", 1): ([fixture(101), fixture(102, status="NS")], 2),
        ("2026-12-19", 2): ([fixture(103)], 2),
    })
    worker, match_db, _ = make_worker(tmp_path, client, clock)

    first = worker.run_once()
    assert first.status == "page_imported"
    assert first.completed_results_new == 1
    assert first.non_final_or_unsettled_skipped == 1
    assert client.calls == [("2026-12-19", 1, "Africa/Lagos")]
    cursor = worker.cursor.current()
    assert cursor["current_date"] == "2026-12-19"
    assert cursor["current_page"] == 2

    clock.advance(1)
    second = worker.run_once()
    assert second.status == "page_imported"
    assert second.completed_results_new == 1
    assert client.calls[-1] == ("2026-12-19", 2, "Africa/Lagos")
    cursor = worker.cursor.current()
    assert cursor["completed"] == 1
    assert cursor["current_date"] == "2026-12-20"

    store = CanonicalMatchStore(match_db)
    assert store.observation_count() == 2
    store.close()
    assert len(worker.cursor.events()) == 2


def test_results_worker_does_not_call_provider_when_disabled(tmp_path):
    clock = Clock()
    client = FakeClient({})
    worker, _, _ = make_worker(tmp_path, client, clock, enabled=False)

    result = worker.run_once()
    assert result.status == "disabled_by_configuration"
    assert client.calls == []


def test_results_worker_extends_completed_cursor_when_new_local_day_arrives(tmp_path):
    clock = Clock()
    client = FakeClient({
        ("2026-12-19", 1): ([], 1),
        ("2026-12-20", 1): ([fixture(104)], 1),
    })
    worker, _, _ = make_worker(tmp_path, client, clock)

    first = worker.run_once()
    assert first.status == "page_imported"
    assert worker.cursor.current()["completed"] == 1

    clock.advance(24 * 60 * 60)
    second = worker.run_once()
    assert second.status == "page_imported", second.error_code
    assert second.requested_date == "2026-12-20"
    assert client.calls[-1] == ("2026-12-20", 1, "Africa/Lagos")


def test_results_worker_rejects_changed_durable_start_date(tmp_path):
    clock = Clock()
    client = FakeClient({("2026-12-19", 1): ([], 1)})
    worker, _, _ = make_worker(tmp_path, client, clock)
    worker.run_once()

    changed = ResultsBackfillWorker(
        match_database=tmp_path / "matches.sqlite",
        scheduler_database=tmp_path / "scheduler.sqlite",
        start_date="2026-12-18",
        interval_seconds=1,
        lease_seconds=60,
        client_factory=lambda: client,
        clock=clock,
        enabled=True,
    )
    with pytest.raises(ValueError, match="differs from durable cursor"):
        changed.run_once()


def test_results_worker_quarantines_malformed_provider_fixture(tmp_path):
    clock = Clock()
    malformed = fixture(105)
    malformed["fixture"]["date"] = "not-a-date"
    client = FakeClient({("2026-12-19", 1): ([malformed], 1)})
    worker, match_db, _ = make_worker(tmp_path, client, clock)

    result = worker.run_once()
    assert result.status == "failed"
    health = worker.polling.health("api-football-results-backfill")
    assert health["quarantined_at"] is not None

    store = CanonicalMatchStore(match_db)
    assert store.observation_count() == 0
    store.close()



def test_results_worker_renews_lease_during_slow_provider_fetch(tmp_path):
    class SlowClient(FakeClient):
        def fetch_completed_fixtures_page(self, requested_date, *, page, timezone_name):
            time.sleep(0.04)
            return super().fetch_completed_fixtures_page(
                requested_date, page=page, timezone_name=timezone_name
            )

    clock = Clock()
    client = SlowClient({("2026-12-19", 1): ([fixture(106)], 1)})
    worker, _, _ = make_worker(
        tmp_path, client, clock, heartbeat_interval_seconds=0.005
    )
    original_renew = worker.polling.renew
    renewals = []

    def tracked_renew(*args, **kwargs):
        result = original_renew(*args, **kwargs)
        renewals.append(True)
        return result

    worker.polling.renew = tracked_renew
    result = worker.run_once()

    assert result.status == "page_imported"
    assert renewals



def test_results_worker_renews_lease_before_each_persisted_fixture(tmp_path):
    clock = Clock()
    client = FakeClient({
        ("2026-12-19", 1): ([fixture(107), fixture(108), fixture(109)], 1),
    })
    worker, _, _ = make_worker(tmp_path, client, clock)
    original_renew = worker.polling.renew
    renewals = []

    def tracked_renew(*args, **kwargs):
        result = original_renew(*args, **kwargs)
        renewals.append(True)
        return result

    worker.polling.renew = tracked_renew
    result = worker.run_once()

    assert result.status == "page_imported"
    # One renewal per fixture, in addition to any lease maintenance elsewhere.
    assert len(renewals) >= 3


def test_results_worker_renews_lease_across_slow_per_record_persistence(tmp_path, monkeypatch):
    clock = Clock()
    client = FakeClient({
        ("2026-12-19", 1): ([fixture(110), fixture(111), fixture(112)], 1),
    })
    worker, match_db, _ = make_worker(tmp_path, client, clock)
    original_record = CanonicalMatchStore.record_observation
    persisted_ids = []

    def slow_record(store, record):
        result = original_record(store, record)
        persisted_ids.append(record.match_id)
        # Three writes take 105 seconds, longer than the 60-second lease.
        # Each next per-record renewal must extend the lease before it expires.
        clock.advance(35)
        return result

    monkeypatch.setattr(CanonicalMatchStore, "record_observation", slow_record)
    result = worker.run_once()

    assert result.status == "page_imported"
    assert result.completed_results_new == 3
    assert len(persisted_ids) == 3
    assert clock() - START == timedelta(seconds=105)
    store = CanonicalMatchStore(match_db)
    assert store.observation_count() == 3
    store.close()
