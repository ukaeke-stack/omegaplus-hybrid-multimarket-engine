from datetime import date, datetime, timezone

from omegaplus_engine.data.result_versions import ResultVersion
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.validation.over25_outcomes import build_historical_over25_outcomes

UTC = timezone.utc


def fixture(mid, precision="timestamp"):
    kickoff = datetime(2025, 3, 1, 15, tzinfo=UTC)
    return CanonicalMatchV2(
        match_id=mid, competition_id="league", competition_name="League",
        country="X", season="2025", round=None, match_date=date(2025, 3, 1),
        kickoff_utc=kickoff if precision == "timestamp" else None,
        date_precision=precision, home_team="Home", away_team="Away",
        home_goals=88, away_goals=88, source="provider-a",
        retrieved_at_utc=datetime(2025, 3, 4, tzinfo=UTC),
        upstream_source="feed", upstream_source_url="https://example.test",
        upstream_licence="CC0",
    )


def version(mid, status, recorded, home=None, away=None, prior=None):
    return ResultVersion(
        match_id=mid, source="provider-a",
        source_result_id=f"r-{mid}-{recorded.isoformat()}",
        status=status, home_goals=home, away_goals=away,
        recorded_at_utc=recorded, supersedes_version_id=prior,
    )


def test_outcomes_use_latest_final_revision_and_preserve_availability():
    first = version("m1", "final", datetime(2025, 3, 1, 18, tzinfo=UTC), 1, 1)
    corrected = version(
        "m1", "final", datetime(2025, 3, 2, 10, tzinfo=UTC), 2, 1,
        prior=first.version_id,
    )
    built = build_historical_over25_outcomes([fixture("m1")], [first, corrected])
    assert len(built.outcomes) == 1
    assert built.outcomes[0].over_2_5 is True
    assert built.outcomes[0].result_available_at_utc == corrected.recorded_at_utc


def test_latest_void_or_provisional_revision_is_not_reused_as_final():
    final = version("voided", "final", datetime(2025, 3, 1, 18, tzinfo=UTC), 3, 0)
    void = version(
        "voided", "void", datetime(2025, 3, 2, 10, tzinfo=UTC),
        prior=final.version_id,
    )
    provisional = version(
        "pending", "provisional", datetime(2025, 3, 1, 18, tzinfo=UTC), 1, 0
    )
    built = build_historical_over25_outcomes(
        [fixture("voided"), fixture("pending"), fixture("missing")],
        [final, void, provisional],
    )
    assert built.outcomes == ()
    assert built.void_excluded == 1
    assert built.missing_or_provisional_excluded == 2


def test_date_only_fixtures_are_excluded():
    built = build_historical_over25_outcomes([fixture("date-only", "date")], [])
    assert built.outcomes == ()
    assert built.date_only_excluded == 1
