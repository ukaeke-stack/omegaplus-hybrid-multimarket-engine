from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.api.fixtures import (
    FixtureSnapshot,
    fixture_response,
    market_availability_response,
    market_catalog_response,
)

UTC = timezone.utc


def _fixture(**overrides):
    values = {
        "match_id": "match-123",
        "competition_id": "league-1",
        "competition_name": "Premier Division",
        "country": "Nigeria",
        "season": "2026/27",
        "kickoff_utc": datetime(2026, 12, 20, 15, tzinfo=UTC),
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


def test_fixture_response_preserves_identity_status_and_freshness():
    result = fixture_response(_fixture())
    assert result["match_id"] == "match-123"
    assert result["competition"] == {
        "id": "league-1", "name": "Premier Division", "country": "Nigeria"
    }
    assert result["kickoff_utc"] == "2026-12-20T15:00:00Z"
    assert result["home_team"] == {"id": "team-home", "name": "Home FC"}
    assert result["away_team"] == {"id": "team-away", "name": "Away FC"}
    assert result["status"] == "scheduled"
    assert result["verification"] == "verified"
    assert result["source_freshness"] == {
        "retrieved_at_utc": "2026-12-20T10:00:00Z", "stale": False
    }


@pytest.mark.parametrize("status", [
    "live", "completed", "postponed", "cancelled", "abandoned", "unknown"
])
def test_fixture_response_preserves_non_scheduled_states(status):
    assert fixture_response(_fixture(status=status))["status"] == status


@pytest.mark.parametrize("verification", ["unverified", "conflicted"])
def test_fixture_response_does_not_upgrade_unverified_identity(verification):
    assert fixture_response(_fixture(verification=verification))["verification"] == verification


def test_fixture_response_normalizes_timezone_and_exposes_stale_flag():
    result = fixture_response(_fixture(
        kickoff_utc=datetime(2026, 12, 20, 16, tzinfo=timezone(timedelta(hours=1))),
        retrieved_at_utc=datetime(2026, 12, 20, 11, tzinfo=timezone(timedelta(hours=1))),
        stale=True,
    ))
    assert result["kickoff_utc"] == "2026-12-20T15:00:00Z"
    assert result["source_freshness"] == {
        "retrieved_at_utc": "2026-12-20T10:00:00Z", "stale": True
    }


def test_fixture_rejects_naive_timestamps_and_duplicate_teams():
    with pytest.raises(ValueError, match="timezone-aware"):
        _fixture(kickoff_utc=datetime(2026, 12, 20, 15))
    with pytest.raises(ValueError, match="team IDs must differ"):
        _fixture(away_team_id="team-home")


def test_market_catalogue_uses_canonical_market_readiness():
    result = market_catalog_response()
    over = next(item for item in result["data"] if item["market_id"] == "over_2_5")
    planned = next(item for item in result["data"] if item["market_id"] == "match_result_1x2")
    assert over["readiness"] == "research_only"
    assert over["availability"] == "research_opt_in_required"
    assert planned["readiness"] == "planned"
    assert planned["availability"] == "unavailable"


def test_market_availability_requires_model_and_research_opt_in():
    result = market_availability_response(
        ["over_2_5", "match_result_1x2"],
        fixture=_fixture(),
        supported_market_ids=["over_2_5"],
        research_opt_in=False,
    )
    assert result["data"] == [
        {
            "market_id": "over_2_5",
            "readiness": "research_only",
            "availability": "research_opt_in_required",
            "reason": "RESEARCH_OPT_IN_REQUIRED",
        },
        {
            "market_id": "match_result_1x2",
            "readiness": "planned",
            "availability": "unavailable",
            "reason": "MARKET_PLANNED",
        },
    ]


def test_market_availability_returns_available_only_for_research_opted_in_model():
    result = market_availability_response(
        ["over_2_5"], fixture=_fixture(), supported_market_ids=["over_2_5"], research_opt_in=True
    )
    assert result["data"][0]["availability"] == "available"
    assert result["data"][0]["readiness"] == "research_only"


def test_market_availability_reports_missing_specialist_without_fallback():
    result = market_availability_response(
        ["over_2_5"], fixture=_fixture(), supported_market_ids=[], research_opt_in=True
    )
    assert result["data"][0]["availability"] == "unavailable"
    assert result["data"][0]["reason"] == "NO_SPECIALIST_MODEL"


def test_unknown_market_is_rejected_instead_of_guessed():
    with pytest.raises(KeyError, match="Unknown market_id"):
        market_availability_response(
            ["over_2_5_typo"], fixture=_fixture(), supported_market_ids=["over_2_5"], research_opt_in=True
        )



@pytest.mark.parametrize(
    ("fixture_overrides", "expected_reason"),
    [
        ({"stale": True}, "STALE_FIXTURE_DATA"),
        ({"verification": "unverified"}, "FIXTURE_NOT_VERIFIED"),
        ({"verification": "conflicted"}, "FIXTURE_NOT_VERIFIED"),
        ({"status": "live"}, "FIXTURE_NOT_PREMATCH"),
        ({"status": "completed"}, "FIXTURE_NOT_PREMATCH"),
        ({"status": "postponed"}, "FIXTURE_NOT_PREMATCH"),
        ({"status": "cancelled"}, "FIXTURE_NOT_PREMATCH"),
        ({"status": "abandoned"}, "FIXTURE_NOT_PREMATCH"),
        ({"status": "unknown"}, "FIXTURE_NOT_PREMATCH"),
    ],
)
def test_fixture_state_blocks_market_availability(fixture_overrides, expected_reason):
    result = market_availability_response(
        ["over_2_5"],
        fixture=_fixture(**fixture_overrides),
        supported_market_ids=["over_2_5"],
        research_opt_in=True,
    )
    assert result["data"][0]["availability"] == "unavailable"
    assert result["data"][0]["reason"] == expected_reason


def test_market_availability_rejects_duplicate_requested_markets():
    with pytest.raises(ValueError, match="market_ids must not contain duplicates"):
        market_availability_response(
            ["over_2_5", "over_2_5"],
            fixture=_fixture(),
            supported_market_ids=["over_2_5"],
            research_opt_in=True,
        )


def test_market_availability_rejects_duplicate_model_registrations():
    with pytest.raises(ValueError, match="supported_market_ids must not contain duplicates"):
        market_availability_response(
            ["over_2_5"],
            fixture=_fixture(),
            supported_market_ids=["over_2_5", "over_2_5"],
            research_opt_in=True,
        )


def test_market_availability_rejects_unknown_model_registration():
    with pytest.raises(KeyError, match="Unknown market_id"):
        market_availability_response(
            ["over_2_5"],
            fixture=_fixture(),
            supported_market_ids=["over_2_5_typo"],
            research_opt_in=True,
        )


def test_market_availability_requires_explicit_boolean_opt_in():
    with pytest.raises(ValueError, match="research_opt_in must be an explicit boolean"):
        market_availability_response(
            ["over_2_5"],
            fixture=_fixture(),
            supported_market_ids=["over_2_5"],
            research_opt_in=1,
        )
