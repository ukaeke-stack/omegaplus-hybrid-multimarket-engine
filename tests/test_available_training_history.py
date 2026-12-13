from datetime import date, datetime, timezone

from omegaplus_engine.data.availability_dataset import build_available_training_history
from omegaplus_engine.data.result_versions import ResultVersion
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2

UTC = timezone.utc
CUTOFF = datetime(2025, 9, 1, tzinfo=UTC)


def fixture(mid, day, *, precision="timestamp"):
    kickoff = datetime(2025, 8, day, 15, tzinfo=UTC) if precision == "timestamp" else None
    return CanonicalMatchV2(
        match_id=mid, competition_id="league", competition_name="League",
        country="Country", season="2025", round=None,
        match_date=date(2025, 8, day), kickoff_utc=kickoff,
        date_precision=precision, home_team="Home FC", away_team="Away FC",
        home_goals=99, away_goals=99, source="provider-a",
        retrieved_at_utc=CUTOFF, upstream_source="provider",
        upstream_source_url="https://example.test", upstream_licence="CC0",
    )


def result(mid, day, status="final"):
    return ResultVersion(
        match_id=mid, source="provider-a", source_result_id=f"src-{mid}",
        status=status,
        home_goals=None if status == "void" else 1,
        away_goals=None if status == "void" else 2,
        recorded_at_utc=datetime(2025, 8, day, 20, tzinfo=UTC),
    )


def test_training_history_uses_ledger_scores_and_excludes_unavailable_rows():
    rows = [
        fixture("final", 1),
        fixture("provisional", 2),
        fixture("void", 3),
        fixture("date-only", 4, precision="date"),
    ]
    versions = [
        result("final", 1),
        result("provisional", 2, "provisional"),
        result("void", 3, "void"),
    ]
    history = build_available_training_history(
        rows, versions, training_as_of_utc=CUTOFF
    )
    assert [row.match_id for row in history.records] == ["final"]
    assert (history.records[0].home_goals, history.records[0].away_goals) == (1, 2)
    assert history.date_only_excluded == 1
    assert history.missing_or_provisional_excluded == 1
    assert history.void_excluded == 1


def test_training_history_excludes_results_not_observed_by_cutoff():
    row = fixture("late", 1)
    late = ResultVersion(
        match_id="late", source="provider-a", source_result_id="src-late",
        status="final", home_goals=3, away_goals=0,
        recorded_at_utc=datetime(2025, 9, 2, tzinfo=UTC),
    )
    history = build_available_training_history(
        [row], [late], training_as_of_utc=CUTOFF
    )
    assert history.records == ()
    assert history.missing_or_provisional_excluded == 1


def test_training_history_excludes_fixtures_at_or_after_cutoff():
    future = CanonicalMatchV2(
        match_id="future", competition_id="league", competition_name="League",
        country="Country", season="2025", round=None,
        match_date=date(2025, 9, 1),
        kickoff_utc=datetime(2025, 9, 1, 0, tzinfo=UTC),
        date_precision="timestamp", home_team="Home FC", away_team="Away FC",
        home_goals=0, away_goals=0, source="provider-a",
        retrieved_at_utc=CUTOFF, upstream_source="provider",
        upstream_source_url="https://example.test", upstream_licence="CC0",
    )
    history = build_available_training_history(
        [future], [result("future", 1)], training_as_of_utc=CUTOFF
    )
    assert history.records == ()
    assert history.future_fixtures_excluded == 1
