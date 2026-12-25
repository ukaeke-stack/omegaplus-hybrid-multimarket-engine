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
    assert report.conflicting_fixture_groups == 0


def test_audit_flags_conflicting_results_for_same_fixture():
    report = audit_dataset([
        match("provider-a", 2, 1, "provider-a"),
        match("provider-b", 1, 0, "provider-b"),
    ])
    assert report.duplicate_fixture_groups == 1
    assert report.conflicting_fixture_groups == 1
    assert report.has_conflicts


def test_empty_dataset_has_no_rate_or_date_range():
    report = audit_dataset([])
    assert report.row_count == 0
    assert report.over_2_5_rate is None
    assert report.earliest_kickoff is None
