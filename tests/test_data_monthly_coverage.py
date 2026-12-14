from datetime import datetime, timezone

from omegaplus_engine.data.coverage import (
    audit_monthly_coverage,
    season_label,
    summarize_season_coverage,
)
from omegaplus_engine.data.ingest import MatchRecord


def match(match_id: str, competition: str, kickoff: str) -> MatchRecord:
    timestamp = datetime.fromisoformat(kickoff).astimezone(timezone.utc)
    return MatchRecord(
        match_id=match_id,
        kickoff_utc=timestamp,
        competition=competition,
        home_team="Home",
        away_team="Away",
        home_goals=1,
        away_goals=2,
        source="provider",
        retrieved_at_utc=timestamp,
    )


def test_monthly_coverage_reports_gaps_per_competition():
    records = [
        match("a", "League A", "2025-01-10T15:00:00+00:00"),
        match("b", "League A", "2025-03-10T15:00:00+00:00"),
        match("c", "League B", "2025-03-11T15:00:00+00:00"),
    ]
    report = audit_monthly_coverage(records)
    assert report.row_count == 3
    assert report.missing_month_count == 1
    league_a, league_b = report.competitions
    assert league_a.first_month == "2025-01"
    assert league_a.last_month == "2025-03"
    assert league_a.missing_months == ("2025-02",)
    assert league_a.match_count == 2
    assert league_b.month_coverage_rate == 1.0


def test_monthly_coverage_handles_year_boundary_and_empty_input():
    records = [
        match("a", "League A", "2024-12-30T23:00:00+00:00"),
        match("b", "League A", "2025-01-02T01:00:00+00:00"),
    ]
    report = audit_monthly_coverage(records)
    assert [bucket.month for bucket in report.month_buckets] == ["2024-12", "2025-01"]
    assert report.competitions[0].missing_months == ()
    empty = audit_monthly_coverage([])
    assert empty.row_count == 0
    assert empty.competitions == ()


def test_existing_season_coverage_remains_available():
    records = [match("a", "League A", "2025-08-10T15:00:00+00:00")]
    assert season_label(records[0].kickoff_utc) == "2025-26"
    assert summarize_season_coverage(records)[0].match_count == 1
