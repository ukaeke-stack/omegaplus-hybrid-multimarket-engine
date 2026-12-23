from datetime import datetime, timedelta, timezone
import json

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.match_store import CanonicalMatchStore
from omegaplus_engine.data.statistics_worker import StatisticsBackfillWorker
from omegaplus_engine.data.fixture_statistics import FixtureStatisticsStore
from omegaplus_engine.data.provider_authorization import ProviderAuthorization


START = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)


def make_test_authorization(*, competitions=frozenset({"Example League"}), purposes=frozenset({"collection", "retention"})):
    return ProviderAuthorization(
        source_name="api-football",
        approval_reference="synthetic-test-approval",
        rights_review_reference="synthetic-test-review",
        terms_version="synthetic-test-terms",
        effective_from_utc=START - timedelta(days=1),
        effective_until_utc=START + timedelta(days=365),
        approved_competitions=competitions,
        permitted_purposes=purposes,
        reviewer_id="test-reviewer",
        reviewed_at_utc=START - timedelta(days=2),
    )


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
        sport_id="football",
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
        authorization=make_test_authorization(),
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
    assert {row["approval_reference"] for row in snapshot} == {"synthetic-test-approval"}
    assert {row["rights_review_reference"] for row in snapshot} == {"synthetic-test-review"}
    assert {row["competition"] for row in snapshot} == {"Example League"}
    assert {row["retrieved_at_utc"] for row in snapshot} == {
        START.isoformat().replace("+00:00", "Z")
    }

    events = worker.state.events(123)
    assert [event["event_type"] for event in events] == ["complete"]

    clock.advance(1)
    second = worker.run_once()
    assert second.status == "idle_no_due_fixtures"
    assert client.calls == [(123, False)]



def test_statistics_worker_rejects_backwards_fetch_clock_without_persisting(tmp_path):
    clock = Clock()

    class BackwardsClockClient(FakeClient):
        def fetch_fixture_statistics(self, fixture_id, *, include_halves=False):
            clock.value = START - timedelta(seconds=1)
            return statistics_response()

    client = BackwardsClockClient(statistics_response())
    worker, stats_db, _ = make_worker(tmp_path, client, clock)

    result = worker.run_once()

    assert result.status == "failed"
    assert result.error_code == "ValueError"
    store = FixtureStatisticsStore(stats_db)
    assert store.observation_count() == 0
    store.close()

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


def test_worker_refuses_provider_call_when_competition_is_not_authorized(tmp_path):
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
        enabled=True,
        authorization=make_test_authorization(competitions=frozenset({"Different League"})),
    )

    result = worker.run_once()

    assert result.status == "failed"
    assert result.error_code == "PermissionError"
    assert client.calls == []
    store = FixtureStatisticsStore(tmp_path / "statistics.sqlite")
    assert store.observation_count() == 0
    store.close()


def test_worker_refuses_collection_without_real_authorization_object(tmp_path):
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
        enabled=True,
    )

    result = worker.run_once()

    assert result.status == "rights_authorization_required"
    assert client.calls == []


def test_worker_requires_retention_permission_before_provider_call(tmp_path):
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
        enabled=True,
        authorization=make_test_authorization(purposes=frozenset({"collection"})),
    )

    result = worker.run_once()

    assert result.status == "failed"
    assert result.error_code == "PermissionError"
    assert client.calls == []


def test_worker_rechecks_collection_rights_at_network_boundary(tmp_path):
    clock = Clock()
    client = FakeClient(statistics_response())
    match_db = tmp_path / "matches.sqlite"
    seed_completed_match(match_db)
    authorization = make_test_authorization()
    authorization = ProviderAuthorization(
        source_name=authorization.source_name,
        approval_reference=authorization.approval_reference,
        rights_review_reference=authorization.rights_review_reference,
        terms_version=authorization.terms_version,
        effective_from_utc=authorization.effective_from_utc,
        effective_until_utc=START + timedelta(seconds=2),
        approved_competitions=authorization.approved_competitions,
        permitted_purposes=authorization.permitted_purposes,
        reviewer_id=authorization.reviewer_id,
        reviewed_at_utc=authorization.reviewed_at_utc,
    )

    def expire_authorization_before_request():
        clock.advance(3)
        return client

    worker = StatisticsBackfillWorker(
        match_database=match_db,
        statistics_database=tmp_path / "statistics.sqlite",
        scheduler_database=tmp_path / "scheduler.sqlite",
        interval_seconds=1, lease_seconds=60,
        client_factory=expire_authorization_before_request,
        clock=clock, heartbeat_interval_seconds=10, enabled=True,
        authorization=authorization,
    )

    result = worker.run_once()

    assert result.status == "failed"
    assert result.error_code == "PermissionError"
    assert client.calls == []


def test_worker_uses_latest_competition_observation_for_authorization_scope(tmp_path):
    clock = Clock()
    match_db = tmp_path / "matches.sqlite"
    match_store = CanonicalMatchStore(match_db)
    match_store.record_observation(MatchRecord(
        match_id="api-football:123",
        kickoff_utc=START - timedelta(days=1),
        competition="Obsolete Competition Name",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=2,
        away_goals=1,
        source="api-football",
        retrieved_at_utc=START - timedelta(hours=1),
        sport_id="football",
    ))
    match_store.record_observation(MatchRecord(
        match_id="api-football:123",
        kickoff_utc=START - timedelta(days=1),
        competition="Example League",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=2,
        away_goals=1,
        source="api-football",
        retrieved_at_utc=START,
        sport_id="football",
    ))
    match_store.close()
    client = FakeClient(statistics_response())
    worker = StatisticsBackfillWorker(
        match_database=match_db,
        statistics_database=tmp_path / "statistics.sqlite",
        scheduler_database=tmp_path / "scheduler.sqlite",
        interval_seconds=1,
        lease_seconds=60,
        timezone_name="Africa/Lagos",
        client_factory=lambda: client,
        clock=clock,
        heartbeat_interval_seconds=10,
        enabled=True,
        authorization=make_test_authorization(),
    )

    result = worker.run_once()

    assert result.status == "complete"
    assert client.calls == [(123, False)]
