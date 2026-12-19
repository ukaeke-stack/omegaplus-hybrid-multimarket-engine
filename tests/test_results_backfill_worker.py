from datetime import datetime, timedelta, timezone
import time
import threading

import pytest

from omegaplus_engine.data.match_store import CanonicalMatchStore
from omegaplus_engine.data.results_backfill_worker import (
    ResultsBackfillWorker,
    TransactionalResultsBackfillWorker,
)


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



def test_transactional_results_worker_commits_page_and_cursor_atomically(tmp_path):
    clock = Clock()
    client = FakeClient({
        ("2026-12-19", 1): ([fixture(201), fixture(202, status="NS")], 2),
        ("2026-12-19", 2): ([fixture(203)], 2),
    })
    database = tmp_path / "transactional.sqlite"
    worker = TransactionalResultsBackfillWorker(
        database=database,
        scheduler_database=tmp_path / "scheduler.sqlite",
        start_date="2026-12-19",
        interval_seconds=1,
        timezone_name="Africa/Lagos",
        lease_seconds=60,
        client_factory=lambda: client,
        clock=clock,
    )

    first = worker.run_once()
    assert first.status == "page_imported"
    assert first.completed_results_new == 1
    assert first.non_final_or_unsettled_skipped == 1
    cursor = worker.store.cursor()
    assert cursor["current_date"] == "2026-12-19"
    assert cursor["current_page"] == 2

    clock.advance(1)
    second = worker.run_once()
    assert second.status == "page_imported"
    assert second.completed_results_new == 1
    assert worker.store.cursor()["completed"] == 1

    canonical = CanonicalMatchStore(database)
    assert canonical.observation_count() == 2
    canonical.close()
    assert client.calls == [
        ("2026-12-19", 1, "Africa/Lagos"),
        ("2026-12-19", 2, "Africa/Lagos"),
    ]


def test_transactional_results_worker_leaves_cursor_unchanged_on_fetch_failure(tmp_path):
    class BrokenClient:
        def fetch_completed_fixtures_page(self, requested_date, *, page, timezone_name):
            raise RuntimeError("simulated provider failure")

    worker = TransactionalResultsBackfillWorker(
        database=tmp_path / "transactional-failure.sqlite",
        scheduler_database=tmp_path / "scheduler-failure.sqlite",
        start_date="2026-12-19",
        interval_seconds=1,
        lease_seconds=60,
        client_factory=BrokenClient,
        clock=Clock(),
    )
    result = worker.run_once()
    assert result.status == "failed"
    cursor = worker.store.cursor()
    assert cursor["current_page"] == 1
    canonical = CanonicalMatchStore(worker.database)
    assert canonical.observation_count() == 0
    canonical.close()



def test_transactional_worker_recovers_after_commit_before_acknowledgement(tmp_path):
    clock = Clock()
    client = FakeClient({
        ("2026-12-19", 1): ([fixture(301)], 2),
        ("2026-12-19", 2): ([fixture(302)], 2),
    })
    database = tmp_path / "transactional-ack-loss.sqlite"
    worker = TransactionalResultsBackfillWorker(
        database=database,
        scheduler_database=tmp_path / "scheduler-ack-loss.sqlite",
        start_date="2026-12-19",
        interval_seconds=1,
        lease_seconds=60,
        client_factory=lambda: client,
        clock=clock,
    )
    original_commit = worker.store.commit_page
    injected = {"done": False}

    def commit_then_lose_acknowledgement(**kwargs):
        result = original_commit(**kwargs)
        if not injected["done"]:
            injected["done"] = True
            raise RuntimeError("simulated process loss after durable commit")
        return result

    worker.store.commit_page = commit_then_lose_acknowledgement
    first = worker.run_once()
    assert first.status == "failed"
    assert worker.store.cursor()["current_page"] == 2
    canonical = CanonicalMatchStore(database)
    assert canonical.observation_count() == 1
    canonical.close()

    # The first transaction is durable; a restarted worker resumes at page two.
    clock.advance(61)
    worker.store.commit_page = original_commit
    second = worker.run_once()
    assert second.status == "page_imported"
    assert second.requested_date == "2026-12-19"
    assert second.page == 2
    canonical = CanonicalMatchStore(database)
    assert canonical.observation_count() == 2
    canonical.close()


def test_transactional_workers_cannot_process_same_provider_page_concurrently(tmp_path):
    started = threading.Event()
    proceed = threading.Event()

    class BlockingClient(FakeClient):
        def fetch_completed_fixtures_page(self, requested_date, *, page, timezone_name):
            started.set()
            assert proceed.wait(timeout=5)
            return super().fetch_completed_fixtures_page(
                requested_date, page=page, timezone_name=timezone_name
            )

    clock = Clock()
    client = BlockingClient({("2026-12-19", 1): ([fixture(401)], 1)})
    database = tmp_path / "shared-results.sqlite"
    scheduler = tmp_path / "shared-scheduler.sqlite"
    kwargs = dict(
        database=database,
        scheduler_database=scheduler,
        start_date="2026-12-19",
        interval_seconds=1,
        lease_seconds=60,
        client_factory=lambda: client,
        clock=clock,
    )
    first_worker = TransactionalResultsBackfillWorker(**kwargs)
    second_worker = TransactionalResultsBackfillWorker(**kwargs)
    outcomes = []

    thread = threading.Thread(target=lambda: outcomes.append(first_worker.run_once()))
    thread.start()
    assert started.wait(timeout=5)
    second = second_worker.run_once()
    assert second.status == "not_due_or_lease_held"
    proceed.set()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert outcomes[0].status == "page_imported"

    canonical = CanonicalMatchStore(database)
    assert canonical.observation_count() == 1
    canonical.close()


def test_results_worker_closes_canonical_store_before_releasing_provider_lease(
    tmp_path, monkeypatch
):
    from omegaplus_engine.data import results_backfill_worker as worker_module

    clock = Clock()
    client = FakeClient({("2026-12-19", 1): ([fixture(501)], 1)})
    worker, _, _ = make_worker(tmp_path, client, clock)
    original_close = CanonicalMatchStore.close
    state = {"closed": False}
    finish_observations = []

    def tracked_close(store):
        original_close(store)
        state["closed"] = True

    original_finish = worker.polling.finish

    def tracked_finish(*args, **kwargs):
        finish_observations.append(state["closed"])
        return original_finish(*args, **kwargs)

    monkeypatch.setattr(CanonicalMatchStore, "close", tracked_close)
    worker.polling.finish = tracked_finish

    result = worker.run_once()

    assert result.status == "page_imported"
    assert finish_observations == [True]

def test_legacy_results_worker_refuses_cycle_after_maintenance_request(tmp_path):
    from omegaplus_engine.markets.polling import ProviderPollingRegistry

    clock = Clock()
    client = FakeClient({("2026-12-19", 1): ([fixture(901)], 1)})
    worker, _, scheduler_db = make_worker(tmp_path, client, clock)
    polling = ProviderPollingRegistry(scheduler_db, lease_seconds=60)
    maintenance = polling.request_maintenance(owner="migration-708", now=clock())

    result = worker.run_once()

    assert result.status == "maintenance_requested"
    assert client.calls == []
    assert polling.maintenance_readiness(
        maintenance_token=maintenance, now=clock()
    )["ready"] is True


def test_transactional_results_worker_refuses_cycle_after_maintenance_request(tmp_path):
    from omegaplus_engine.markets.polling import ProviderPollingRegistry

    clock = Clock()
    client = FakeClient({("2026-12-19", 1): ([fixture(902)], 1)})
    scheduler_db = tmp_path / "scheduler.sqlite"
    worker = TransactionalResultsBackfillWorker(
        database=tmp_path / "results.sqlite",
        scheduler_database=scheduler_db,
        start_date="2026-12-19",
        interval_seconds=1,
        timezone_name="Africa/Lagos",
        lease_seconds=60,
        client_factory=lambda: client,
        clock=clock,
    )
    polling = ProviderPollingRegistry(scheduler_db, lease_seconds=60)
    maintenance = polling.request_maintenance(owner="migration-708", now=clock())

    result = worker.run_once()

    assert result.status == "maintenance_requested"
    assert client.calls == []
    assert polling.maintenance_readiness(
        maintenance_token=maintenance, now=clock()
    )["ready"] is True

def test_maintenance_requested_during_fetch_waits_for_results_worker_ack(tmp_path):
    from omegaplus_engine.markets.polling import ProviderPollingRegistry

    started = threading.Event()
    proceed = threading.Event()

    class BlockingClient(FakeClient):
        def fetch_completed_fixtures_page(self, requested_date, *, page, timezone_name):
            started.set()
            assert proceed.wait(timeout=5)
            return super().fetch_completed_fixtures_page(
                requested_date, page=page, timezone_name=timezone_name
            )

    clock = Clock()
    client = BlockingClient({("2026-12-19", 1): ([fixture(903)], 1)})
    worker, _, scheduler_db = make_worker(tmp_path, client, clock)
    polling = ProviderPollingRegistry(scheduler_db, lease_seconds=60)
    outcomes = []
    thread = threading.Thread(target=lambda: outcomes.append(worker.run_once()))
    thread.start()
    assert started.wait(timeout=5)

    maintenance = polling.request_maintenance(owner="migration-708", now=clock())
    readiness = polling.maintenance_readiness(
        maintenance_token=maintenance, now=clock()
    )
    assert readiness["ready"] is False
    assert len(readiness["active_worker_cycles"]) == 1

    proceed.set()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert outcomes[0].status == "page_imported"
    readiness = polling.maintenance_readiness(
        maintenance_token=maintenance, now=clock()
    )
    assert readiness["ready"] is True
    assert readiness["active_worker_cycles"] == []
    assert len(readiness["acknowledgements"]) == 1
