from datetime import date, datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.validation.fixture_run_planner import plan_fixture_runs

UTC = timezone.utc
NOW = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)


def fixture(match_id="m-1", *, kickoff=NOW + timedelta(hours=2),
            retrieved=NOW - timedelta(minutes=2), precision="timestamp",
            source="licensed-feed"):
    return CanonicalMatchV2(
        match_id=match_id, competition_id="league-1", competition_name="League",
        country="Nigeria", season="2026", round=None, match_date=kickoff.date(),
        kickoff_utc=kickoff if precision == "timestamp" else None,
        date_precision=precision, home_team="Home FC", away_team="Away FC",
        home_goals=0, away_goals=0, source=source, retrieved_at_utc=retrieved,
        upstream_source="Licensed Feed", upstream_source_url="https://feed.example",
        upstream_licence="contract-reference",
    )


def source(enabled=True):
    return DataSource(
        source_id="licensed-feed", provider_name="Licensed Feed",
        source_type="licensed_feed", enabled=enabled,
    )


def plan(rows, statuses=None, sources=None, **kwargs):
    return plan_fixture_runs(
        rows, fixture_statuses=statuses or {}, sources=sources or {"licensed-feed": source()},
        now_utc=NOW, lookahead=timedelta(days=2),
        max_feed_age=timedelta(hours=1), **kwargs,
    )


def test_future_scheduled_fixture_is_eligible():
    result = plan([fixture()], {"m-1": "scheduled"})
    assert result.eligible_fixture_ids == ("m-1",)
    assert result.counts == {"eligible": 1}


@pytest.mark.parametrize("status", [
    "live", "in_progress", "completed", "postponed", "cancelled", "abandoned",
])
def test_unavailable_fixture_status_is_skipped(status):
    result = plan([fixture()], {"m-1": status})
    assert result.decisions[0].status == "skipped_unavailable"


def test_missing_or_unknown_status_fails_closed():
    assert plan([fixture()]).decisions[0].status == "skipped_unknown_status"
    assert plan([fixture()], {"m-1": "maybe"}).decisions[0].status == "skipped_unknown_status"


def test_date_only_fixture_cannot_be_scheduled():
    result = plan([fixture(precision="date")], {"m-1": "scheduled"})
    assert result.decisions[0].status == "skipped_missing_kickoff"


def test_stale_feed_is_skipped():
    row = fixture(retrieved=NOW - timedelta(hours=3))
    assert plan([row], {"m-1": "scheduled"}).decisions[0].status == "skipped_stale"


def test_duplicate_fixture_ids_are_all_conflicts():
    result = plan([fixture(), fixture(retrieved=NOW - timedelta(minutes=1))],
                  {"m-1": "scheduled"})
    assert [item.status for item in result.decisions] == ["conflict", "conflict"]


def test_started_and_near_kickoff_fixtures_are_skipped():
    started = fixture(kickoff=NOW)
    near = fixture("near", kickoff=NOW + timedelta(minutes=2))
    result = plan([started, near], {"m-1": "scheduled", "near": "scheduled"})
    assert {item.fixture_id: item.status for item in result.decisions} == {
        "m-1": "skipped_started", "near": "skipped_insufficient_lead"
    }


def test_disabled_source_is_skipped():
    result = plan([fixture()], {"m-1": "scheduled"}, {"licensed-feed": source(False)})
    assert result.decisions[0].status == "skipped_source_permission"


def test_outside_lookahead_is_skipped():
    row = fixture(kickoff=NOW + timedelta(days=5))
    assert plan([row], {"m-1": "scheduled"}).decisions[0].status == "skipped_outside_lookahead"


def test_naive_now_and_invalid_windows_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        plan_fixture_runs([], fixture_statuses={}, sources={}, now_utc=datetime(2026, 12, 18),
                          lookahead=timedelta(days=1), max_feed_age=timedelta(hours=1))
    with pytest.raises(ValueError, match="positive"):
        plan_fixture_runs([], fixture_statuses={}, sources={}, now_utc=NOW,
                          lookahead=timedelta(0), max_feed_age=timedelta(hours=1))
