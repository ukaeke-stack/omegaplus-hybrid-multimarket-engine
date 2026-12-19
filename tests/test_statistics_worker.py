from datetime import datetime, timedelta, timezone
import threading
import time
import json

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.match_store import CanonicalMatchStore
from omegaplus_engine.data.statistics_worker import StatisticsBackfillWorker
from omegaplus_engine.data.fixture_statistics import FixtureStatisticsStore
from omegaplus_engine.data.results_maintenance_lock import results_maintenance_lock


START = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)


class Clock:
    def __init__(self, value=START):
        self.value = value

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += timedelta(seconds=seconds)


def seed_completed_match(path, fixture_id=123):
    store = CanonicalMatchStore(path)
    store.record_observation(MatchRecord(
        match_id=f"api-football:{fixture_id}",
        kickoff_utc=START - timedelta(days=1),
        competition="Example League",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=2,
        away_goals=1,
        source="api-football",
        retrieved_at_utc=START,
    ))
    store.close()


def statistics_response():
    return [
        {
            "team": {"id": 10, "name": "Home FC"},
            "statistics": [
                {"type": "Total Shots", "value": 14},
                {"type": "Shots on Goal", "value": 6},
                {"type": "Corner Kicks", "value": 7},
                {"type": "Yellow Cards", "value": 2},
                {"type": "Red Cards", "value": 0},
            ],
        },
        {
            "team": {"id": 20, "name": "Away FC"},
            "statistics": [
                {"type": "Total Shots", "value": 9},
                {"type": "Shots on Goal", "value": 3},
                {"type": "Corner Kicks", "value": 4},
                {"type": "Yellow Cards", "value": 1},
                {"type": "Red Cards", "value": 0},
            ],
        },
    ]


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def fetch_fixture_statistics(self, fixture_id, *, include_halves=False):
        self.calls.append((fixture_id, include_halves))
        return self.response


def make_worker(tmp_path, client, clock, *, interval=1):
    match_db = tmp_path / "matches.sqlite"
    stats_db = tmp_path / "statistics.sqlite"
    scheduler_db = tmp_path / "scheduler.sqlite"
    seed_completed_match(match_db)
    worker = StatisticsBackfillWorker(
        match_database=match_db,
        statistics_database=stats_db,
        scheduler_database=scheduler_db,
        interval_seconds=interval,
        lease_seconds=60,
        timezone_name="Africa/Lagos",
        client_factory=lambda: client,
        clock=clock,
        heartbeat_interval_seconds=10,
        enabled=True,
    )
    return worker, stats_db, scheduler_db


def test_worker_imports_one_completed_fixture_and_persists_completion(tmp_path):
    clock = Clock()
    client = FakeClient(statistics_response())
    worker, stats_db, scheduler_db = make_worker(tmp_path, client, clock)

    result = worker.run_once()
    assert result.status == "complete"
    assert result.fixture_id == 123
    assert result.observations_new == 10
    assert client.calls == [(123, False)]

    store = FixtureStatisticsStore(stats_db)
    snapshot = store.latest_snapshot_for_fixture("api-football:123")
    store.close()
    assert {row["team_id"] for row in snapshot} == {10, 20}

    events = worker.state.events(123)
    assert [event["event_type"] for event in events] == ["complete"]

    clock.advance(1)
    second = worker.run_once()
    assert second.status == "idle_no_due_fixtures"
    assert client.calls == [(123, False)]


def test_worker_retries_empty_statistics_only_after_durable_retry_window(tmp_path):
    clock = Clock()
    client = FakeClient([])
    worker, _, _ = make_worker(tmp_path, client, clock)

    first = worker.run_once()
    assert first.status == "no_statistics"
    assert client.calls == [(123, False)]

    clock.advance(2)
    second = worker.run_once()
    assert second.status == "idle_no_due_fixtures"
    assert client.calls == [(123, False)]
    assert [event["event_type"] for event in worker.state.events(123)] == [
        "no_statistics"
    ]


def test_worker_persists_partial_response_and_does_not_mark_complete(tmp_path):
    clock = Clock()
    client = FakeClient(statistics_response()[:1])
    worker, stats_db, _ = make_worker(tmp_path, client, clock)

    result = worker.run_once()
    assert result.status == "partial"
    assert result.observations_new == 5
    state = worker.state.events(123)
    assert state[-1]["event_type"] == "partial"

    store = FixtureStatisticsStore(stats_db)
    snapshot = store.latest_snapshot_for_fixture("api-football:123")
    store.close()
    assert {row["team_id"] for row in snapshot} == {10}


def test_worker_quarantines_malformed_statistics_instead_of_storing_them(tmp_path):
    clock = Clock()
    malformed = statistics_response()
    malformed[0]["statistics"][0]["value"] = -1
    client = FakeClient(malformed)
    worker, stats_db, _ = make_worker(tmp_path, client, clock)

    result = worker.run_once()
    assert result.status == "failed"
    health = worker.polling.health("api-football-statistics")
    assert health["quarantined_at"] is not None
    assert health["quarantine_reason"] == "ValueError"

    store = FixtureStatisticsStore(stats_db)
    assert store.observation_count() == 0
    store.close()


def test_worker_skips_fixtures_with_existing_complete_two_team_statistics(tmp_path):
    clock = Clock()
    client = FakeClient(statistics_response())
    worker, stats_db, _ = make_worker(tmp_path, client, clock)

    store = FixtureStatisticsStore(stats_db)
    from omegaplus_engine.data.fixture_statistics import fixture_statistics_to_records
    records = fixture_statistics_to_records(
        123, statistics_response(), retrieved_at_utc=START
    )
    for record in records:
        store.record_team_statistics(record)
    store.close()

    result = worker.run_once()
    assert result.status == "idle_no_due_fixtures"
    assert client.calls == []


def test_two_empty_team_rows_are_not_mistaken_for_usable_statistics(tmp_path):
    clock = Clock()
    empty_rows = [
        {"team": {"id": 10, "name": "Home FC"}, "statistics": []},
        {"team": {"id": 20, "name": "Away FC"}, "statistics": []},
    ]
    client = FakeClient(empty_rows)
    worker, _, _ = make_worker(tmp_path, client, clock)

    result = worker.run_once()
    assert result.status == "no_statistics"
    assert worker.state.events(123)[-1]["event_type"] == "no_statistics"


def test_worker_is_disabled_by_default_and_makes_no_provider_request(tmp_path):
    clock = Clock()
    client = FakeClient(statistics_response())
    match_db = tmp_path / "matches.sqlite"
    seed_completed_match(match_db)
    worker = StatisticsBackfillWorker(
        match_database=match_db,
        statistics_database=tmp_path / "statistics.sqlite",
        scheduler_database=tmp_path / "scheduler.sqlite",
        interval_seconds=1,
        lease_seconds=60,
        client_factory=lambda: client,
        clock=clock,
    )
    result = worker.run_once()
    assert result.status == "disabled_by_configuration"
    assert client.calls == []



def test_statistics_worker_waits_for_exclusive_results_maintenance_lock(tmp_path):
    clock = Clock()
    client = FakeClient(statistics_response())
    match_db = tmp_path / "matches.sqlite"
    scheduler_db = tmp_path / "scheduler.sqlite"
    seed_completed_match(match_db)
    worker = StatisticsBackfillWorker(
        match_database=match_db,
        statistics_database=tmp_path / "statistics.sqlite",
        scheduler_database=scheduler_db,
        interval_seconds=1,
        lease_seconds=60,
        client_factory=lambda: client,
        clock=clock,
        enabled=False,
    )

    finished = threading.Event()
    result_holder = []

    with results_maintenance_lock(scheduler_db, exclusive=True):
        thread = threading.Thread(
            target=lambda: (result_holder.append(worker.run_once()), finished.set()),
            daemon=True,
        )
        thread.start()
        time.sleep(0.15)
        assert not finished.is_set()

    thread.join(5)
    assert finished.is_set()
    assert result_holder[0].status == "disabled_by_configuration"
    assert client.calls == []
