from datetime import datetime, timedelta, timezone
import time

import pytest

from omegaplus_engine.data.match_store import CanonicalMatchStore
from omegaplus_engine.data.results_backfill_worker import ResultsBackfillWorker
from omegaplus_engine.data.provider_authorization import ProviderAuthorization


START = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)


def make_test_authorization(*, competitions=frozenset({"*"}), purposes=frozenset({"collection", "retention"})):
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
        authorization=make_test_authorization(),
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
    persisted = store.observations_for_match("api-football:101")[0]
    assert persisted["approval_reference"] == "synthetic-test-approval"
    assert persisted["rights_review_reference"] == "synthetic-test-review"
    assert persisted["retrieved_at_utc"] == START.isoformat().replace("+00:00", "Z")
    store.close()
    assert len(worker.cursor.events()) == 2



def test_results_worker_rejects_backwards_fetch_clock_without_persisting(tmp_path):
    clock = Clock()

    class BackwardsClockClient(FakeClient):
        def fetch_completed_fixtures_page(self, requested_date, *, page, timezone_name):
            clock.value = START - timedelta(seconds=1)
            return ([fixture(110)], 1)

    client = BackwardsClockClient({("2026-12-19", 1): ([fixture(110)], 1)})
    worker, match_db, _ = make_worker(tmp_path, client, clock)

    result = worker.run_once()

    assert result.status == "failed"
    assert result.error_code == "provider_fetch_ValueError"
    store = CanonicalMatchStore(match_db)
    assert store.observation_count() == 0
    store.close()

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
        authorization=make_test_authorization(),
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


def test_results_worker_refuses_collection_without_authorization(tmp_path):
    clock = Clock()
    client = FakeClient({})
    worker, _, _ = make_worker(tmp_path, client, clock)
    worker.authorization = None

    result = worker.run_once()

    assert result.status == "rights_authorization_required"
    assert client.calls == []


def test_results_worker_requires_explicit_provider_wide_scope_before_request(tmp_path):
    clock = Clock()
    client = FakeClient({("2026-12-19", 1): ([fixture(201)], 1)})
    worker, match_db, _ = make_worker(tmp_path, client, clock)
    worker.authorization = make_test_authorization(competitions=frozenset({"Example League"}))

    result = worker.run_once()

    assert result.status == "rights_scope_denied"
    assert client.calls == []
    store = CanonicalMatchStore(match_db)
    assert store.observation_count() == 0
    store.close()


def test_results_worker_wildcard_authorization_still_checks_fixture_retention_scope(tmp_path):
    clock = Clock()
    client = FakeClient({("2026-12-19", 1): ([fixture(202)], 1)})
    worker, match_db, _ = make_worker(tmp_path, client, clock)
    worker.authorization = make_test_authorization(purposes=frozenset({"collection"}))

    result = worker.run_once()

    assert result.status == "rights_scope_denied"
    assert client.calls == []
    store = CanonicalMatchStore(match_db)
    assert store.observation_count() == 0
    store.close()


def test_results_worker_rejects_page_with_missing_competition_before_any_write(tmp_path):
    clock = Clock()
    malformed = fixture(203)
    malformed.pop("league")
    client = FakeClient({("2026-12-19", 1): ([malformed, fixture(204)], 1)})
    worker, match_db, _ = make_worker(tmp_path, client, clock)

    result = worker.run_once()

    assert result.status == "failed"
    assert result.error_code == "provider_fetch_PermissionError"
    store = CanonicalMatchStore(match_db)
    assert store.observation_count() == 0
    store.close()


def test_results_worker_rechecks_rights_at_network_boundary(tmp_path):
    clock = Clock()
    client = FakeClient({("2026-12-19", 1): ([fixture(107)], 1)})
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

    def expire_before_request():
        clock.advance(3)
        return client

    worker = ResultsBackfillWorker(
        match_database=tmp_path / "matches.sqlite",
        scheduler_database=tmp_path / "scheduler.sqlite",
        start_date="2026-12-19", interval_seconds=1, lease_seconds=60,
        client_factory=expire_before_request, clock=clock,
        heartbeat_interval_seconds=10, enabled=True, authorization=authorization,
    )

    result = worker.run_once()

    assert result.status == "failed"
    assert result.error_code == "provider_fetch_PermissionError"
    assert client.calls == []
    store = CanonicalMatchStore(tmp_path / "matches.sqlite")
    assert store.observation_count() == 0
    store.close()
