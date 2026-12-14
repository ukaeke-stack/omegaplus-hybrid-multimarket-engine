from datetime import datetime, timezone

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.quality import audit_dataset


def match(match_id, home_goals=2, away_goals=1, source="source-a", day=1):
    kickoff = datetime(2025, 8, day, 15, tzinfo=timezone.utc)
    return MatchRecord(
        match_id=match_id,
        kickoff_utc=kickoff,
        competition="Example League",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=home_goals,
        away_goals=away_goals,
        source=source,
        retrieved_at_utc=datetime(2025, 8, 2, tzinfo=timezone.utc),
    )


def test_audit_counts_coverage_and_over_25():
    report = audit_dataset([match("a"), match("b", 1, 0, day=2)])
    assert report.row_count == 2
    assert report.competition_count == 1
    assert report.team_count == 2
    assert report.over_2_5_count == 1
    assert report.over_2_5_rate == 0.5
    assert report.unique_fixture_count == 2
    assert report.over_2_5_fixture_rate == 0.5
    assert report.conflicting_fixture_groups == 0


def test_audit_exposes_actionable_conflicting_source_details():
    report = audit_dataset([
        match("provider-a", 2, 1, "provider-a"),
        match("provider-b", 1, 0, "provider-b"),
    ])
    assert report.duplicate_fixture_groups == 1
    assert report.conflicting_fixture_groups == 1
    assert report.has_conflicts
    conflict = report.conflict_details[0]
    assert conflict.competition == "Example League"
    assert conflict.source_match_ids == ("provider-a", "provider-b")
    assert conflict.source_outcomes == (
        ("provider-a", 2, 1),
        ("provider-b", 1, 0),
    )
    assert report.over_2_5_conflicted_fixture_count == 1
    assert report.over_2_5_fixture_rate is None


def test_agreeing_duplicate_rows_count_once_in_fixture_rate():
    report = audit_dataset([
        match("provider-a", 2, 1, "provider-a"),
        match("provider-b", 2, 1, "provider-b"),
        match("other", 0, 1, "provider-a", day=2),
    ])
    assert report.row_count == 3
    assert report.unique_fixture_count == 2
    assert report.duplicate_fixture_groups == 1
    assert report.over_2_5_rate == 2 / 3
    assert report.over_2_5_eligible_fixture_count == 2
    assert report.over_2_5_fixture_rate == 0.5


def test_empty_dataset_has_no_rate_or_date_range():
    report = audit_dataset([])
    assert report.row_count == 0
    assert report.over_2_5_rate is None
    assert report.over_2_5_fixture_rate is None
    assert report.earliest_kickoff is None
