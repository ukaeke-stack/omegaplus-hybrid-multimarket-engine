from datetime import timedelta

import pytest

from omegaplus_engine.data.fixture_store import FixtureStore
from omegaplus_engine.services.match_centre import (
    MatchCentreAccessDenied,
    MatchCentreReadService,
)


class AllowAll:
    def authorize(self, principal, permission):
        return principal == "signed-in-user" and permission == "match_centre:read"


class DenyAll:
    def authorize(self, principal, permission):
        return False


def fixture(record_id, *, kickoff="2026-12-16T15:30:00Z", retrieved="2026-12-16T11:30:00Z",
            status="scheduled", competition_id="league-1", home="Alpha FC", away="Beta FC",
            verified=False):
    return {
        "fixture_id": record_id,
        "kickoff_utc": kickoff,
        "status": status,
        "season": "2026/27",
        "competition": {"id": competition_id, "name": "Premier Division", "country": "Nigeria"},
        "home_team": {"id": "team-" + home, "name": home},
        "away_team": {"id": "team-" + away, "name": away},
        "source": {
            "source_id": "approved-feed",
            "provider": "Approved Feed",
            "record_id": record_id,
            "fingerprint": "fingerprint-" + record_id,
            "retrieved_at_utc": retrieved,
        },
        "verified": verified,
    }


def service_with_records(records, *, authorizer=None, freshness=timedelta(hours=6)):
    # This test helper uses the explicitly approved fixture source below.
    # Keep the trust boundary enabled rather than weakening verified-record checks.
    store = FixtureStore(trusted_source_ids=("approved-feed",))
    if records:
        store.record_observations(records)
    return store, MatchCentreReadService(
        store, authorizer or AllowAll(), freshness_window=freshness
    )


def test_service_requires_authorization_before_reading_store():
    store, service = service_with_records([fixture("one")], authorizer=DenyAll())
    with pytest.raises(MatchCentreAccessDenied):
        service.list_fixtures(principal="anonymous", as_of_utc="2026-12-16T12:00:00Z")
    store.close()


def test_authenticated_principal_and_permission_are_required():
    store, service = service_with_records([fixture("one")])
    with pytest.raises(MatchCentreAccessDenied):
        service.list_fixtures(principal="anonymous", as_of_utc="2026-12-16T12:00:00Z")
    store.close()


def test_empty_store_reports_disconnected_not_empty_success():
    store, service = service_with_records([])
    result = service.list_fixtures(principal="signed-in-user", as_of_utc="2026-12-16T12:00:00Z")
    assert result["data"] == []
    assert result["source"]["state"] == "disconnected"
    assert result["pagination"]["total"] == 0
    store.close()


def test_filters_by_wat_date_status_competition_and_search():
    records = [
        fixture("one", kickoff="2026-12-16T23:30:00Z", status="scheduled"),
        fixture("two", kickoff="2026-12-17T10:00:00Z", status="live",
                competition_id="league-2", home="Gamma FC"),
    ]
    store, service = service_with_records(records)
    result = service.list_fixtures(
        principal="signed-in-user",
        as_of_utc="2026-12-16T12:00:00Z",
        date_wat="2026-12-17",
        statuses=["scheduled"],
        competition_id="league-1",
        search="alpha",
    )
    assert [row["fixture_id"] for row in result["data"]] == ["one"]
    store.close()


def test_pagination_and_sort_are_deterministic():
    records = [
        fixture("late", kickoff="2026-12-16T18:00:00Z"),
        fixture("early", kickoff="2026-12-16T12:00:00Z"),
    ]
    store, service = service_with_records(records)
    result = service.list_fixtures(
        principal="signed-in-user",
        as_of_utc="2026-12-16T12:00:00Z",
        sort="kickoff_desc",
        limit=1,
    )
    assert result["data"][0]["fixture_id"] == "late"
    assert result["pagination"] == {"total": 2, "limit": 1, "offset": 0, "has_more": True}
    store.close()


def test_stale_records_are_excluded_by_default_and_reported():
    store, service = service_with_records(
        [fixture("old", retrieved="2026-12-16T01:00:00Z")]
    )
    result = service.list_fixtures(
        principal="signed-in-user", as_of_utc="2026-12-16T12:00:00Z"
    )
    assert result["data"] == []
    assert result["source"]["state"] == "degraded"
    assert result["source"]["stale_records_excluded"] == 1
    store.close()


def test_include_stale_returns_explicit_stale_marker():
    store, service = service_with_records(
        [fixture("old", retrieved="2026-12-16T01:00:00Z")]
    )
    result = service.list_fixtures(
        principal="signed-in-user",
        as_of_utc="2026-12-16T12:00:00Z",
        include_stale=True,
    )
    assert result["data"][0]["freshness"] == "stale"
    store.close()


def test_conflicting_records_are_excluded_but_counted():
    records = [
        fixture("canonical-one", home="Alpha FC", away="Beta FC"),
        fixture("canonical-two", home="Alpha FC", away="Beta FC"),
    ]
    store, service = service_with_records(records)
    result = service.list_fixtures(
        principal="signed-in-user", as_of_utc="2026-12-16T12:00:00Z"
    )
    assert result["data"] == []
    assert result["source"]["identity_conflict_records"] == 2
    store.close()


def test_unverified_page_scope_count_tracks_only_returned_page():
    records = [
        fixture("verified-first", kickoff="2026-12-16T12:00:00Z", verified=True),
        fixture("unverified-second", kickoff="2026-12-16T13:00:00Z", verified=False),
    ]
    store, service = service_with_records(records)
    first_page = service.list_fixtures(
        principal="signed-in-user",
        as_of_utc="2026-12-16T12:00:00Z",
        limit=1,
        offset=0,
    )
    second_page = service.list_fixtures(
        principal="signed-in-user",
        as_of_utc="2026-12-16T12:00:00Z",
        limit=1,
        offset=1,
    )
    assert first_page["source"]["unverified_records_in_page_scope"] == 0
    assert second_page["source"]["unverified_records_in_page_scope"] == 1
    assert first_page["pagination"]["total"] == second_page["pagination"]["total"] == 2
    store.close()


def test_unverified_records_remain_labelled():
    store, service = service_with_records([fixture("one", verified=False)])
    result = service.list_fixtures(
        principal="signed-in-user", as_of_utc="2026-12-16T12:00:00Z"
    )
    assert result["data"][0]["verified"] is False
    assert result["source"]["unverified_records_in_page_scope"] == 1
    store.close()


@pytest.mark.parametrize("kwargs", [
    {"as_of_utc": "2026-12-16T12:00:00"},
    {"sort": "random"},
    {"limit": 0},
    {"limit": True},
    {"offset": -1},
    {"date_wat": "20261216"},
    {"statuses": ["finished"]},
])
def test_invalid_query_parameters_are_rejected(kwargs):
    store, service = service_with_records([])
    args = {"principal": "signed-in-user", "as_of_utc": "2026-12-16T12:00:00Z"}
    args.update(kwargs)
    with pytest.raises(ValueError):
        service.list_fixtures(**args)
    store.close()


def test_future_source_timestamp_is_rejected_against_as_of_clock():
    store, service = service_with_records([
        fixture("future", retrieved="2026-12-16T13:00:00Z")
    ])
    with pytest.raises(ValueError, match="later than as_of_utc"):
        service.list_fixtures(
            principal="signed-in-user", as_of_utc="2026-12-16T12:00:00Z"
        )
    store.close()
