from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.api.eligibility import evaluate_forecast_request
from omegaplus_engine.api.fixtures import FixtureSnapshot

UTC = timezone.utc
KICKOFF = datetime(2026, 12, 20, 15, tzinfo=UTC)


def _fixture(**overrides):
    values = {
        "match_id": "match-123",
        "competition_id": "league-1",
        "competition_name": "Premier Division",
        "country": "Nigeria",
        "season": "2026/27",
        "kickoff_utc": KICKOFF,
        "home_team_id": "team-home",
        "home_team_name": "Home FC",
        "away_team_id": "team-away",
        "away_team_name": "Away FC",
        "status": "scheduled",
        "verification": "verified",
        "retrieved_at_utc": datetime(2026, 12, 20, 10, tzinfo=UTC),
        "stale": False,
    }
    values.update(overrides)
    return FixtureSnapshot(**values)


def _evaluate(**overrides):
    values = {
        "fixture": _fixture(),
        "market_id": "over_2_5",
        "supported_market_ids": ["over_2_5"],
        "research_opt_in": True,
        "requested_at_utc": datetime(2026, 12, 20, 12, tzinfo=UTC),
        "forecast_cutoff_utc": datetime(2026, 12, 20, 11, 55, tzinfo=UTC),
    }
    values.update(overrides)
    return evaluate_forecast_request(**values)


def test_request_is_eligible_only_when_all_fixture_market_and_timing_gates_pass():
    result = _evaluate()
    assert result.eligible is True
    assert result.reason_code == "ELIGIBLE_RESEARCH_REQUEST"
    assert result.match_id == "match-123"
    assert result.market_id == "over_2_5"


@pytest.mark.parametrize(
    ("fixture_overrides", "expected"),
    [
        ({"stale": True}, "STALE_FIXTURE_DATA"),
        ({"verification": "unverified"}, "FIXTURE_NOT_VERIFIED"),
        ({"verification": "conflicted"}, "FIXTURE_NOT_VERIFIED"),
        ({"status": "live"}, "FIXTURE_NOT_PREMATCH"),
        ({"status": "postponed"}, "FIXTURE_NOT_PREMATCH"),
        ({"status": "completed"}, "FIXTURE_NOT_PREMATCH"),
    ],
)
def test_fixture_gates_block_request_acceptance(fixture_overrides, expected):
    result = _evaluate(fixture=_fixture(**fixture_overrides))
    assert result.eligible is False
    assert result.reason_code == expected


def test_missing_specialist_blocks_request_without_fallback():
    result = _evaluate(supported_market_ids=[])
    assert result.eligible is False
    assert result.reason_code == "NO_SPECIALIST_MODEL"


def test_missing_research_opt_in_blocks_request():
    result = _evaluate(research_opt_in=False)
    assert result.eligible is False
    assert result.reason_code == "RESEARCH_OPT_IN_REQUIRED"


def test_planned_market_is_blocked():
    result = _evaluate(market_id="match_result_1x2")
    assert result.eligible is False
    assert result.reason_code == "MARKET_PLANNED"


def test_cutoff_after_request_is_rejected():
    result = _evaluate(
        forecast_cutoff_utc=datetime(2026, 12, 20, 12, 1, tzinfo=UTC)
    )
    assert result.eligible is False
    assert result.reason_code == "FORECAST_CUTOFF_AFTER_REQUEST"


def test_cutoff_at_or_after_kickoff_is_rejected():
    result = _evaluate(
        forecast_cutoff_utc=KICKOFF,
        requested_at_utc=datetime(2026, 12, 20, 15, 1, tzinfo=UTC),
    )
    assert result.eligible is False
    assert result.reason_code == "FORECAST_CUTOFF_NOT_PREMATCH"


@pytest.mark.parametrize("field", ["requested_at_utc", "forecast_cutoff_utc"])
def test_request_timestamps_must_be_timezone_aware(field):
    with pytest.raises(ValueError, match="timezone-aware"):
        _evaluate(**{field: datetime(2026, 12, 20, 11)})


def test_evaluated_at_timestamp_is_normalized_to_utc():
    offset = timezone(timedelta(hours=2))
    result = _evaluate(
        requested_at_utc=datetime(2026, 12, 20, 14, tzinfo=offset),
        forecast_cutoff_utc=datetime(2026, 12, 20, 13, 55, tzinfo=offset),
    )
    assert result.evaluated_at_utc == datetime(2026, 12, 20, 12, tzinfo=UTC)
    assert result.evaluated_at_utc.utcoffset().total_seconds() == 0
