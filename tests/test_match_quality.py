from datetime import datetime, timedelta, timezone

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.match_quality import build_match_quality_report


KICKOFF = datetime(2025, 8, 10, 15, tzinfo=timezone.utc)


def _match(match_id, source, home_goals=2, away_goals=1, kickoff=KICKOFF):
    return MatchRecord(
        match_id=match_id,
        kickoff_utc=kickoff,
        competition="Premier Division",
        home_team="Alpha FC",
        away_team="Beta FC",
        home_goals=home_goals,
        away_goals=away_goals,
        source=source,
        retrieved_at_utc=kickoff + timedelta(days=1),
    )


def test_quality_report_detects_cross_source_duplicate_without_merging():
    report = build_match_quality_report([
        _match("provider-a-1", "provider-a"),
        _match("provider-b-9", "provider-b"),
    ])

    assert report["record_count"] == 2
    assert report["distinct_match_ids"] == 2
    assert len(report["duplicate_candidate_groups"]) == 1
    assert report["score_conflict_groups"] == []
    assert report["quality_status"] == "review_required"


def test_quality_report_flags_conflicting_scores_and_repeated_source_record():
    report = build_match_quality_report([
        _match("same-id", "provider-a", 2, 1),
        _match("same-id", "provider-a", 1, 1),
    ])

    assert len(report["score_conflict_groups"]) == 1
    assert len(report["repeated_source_records"]) == 1
    assert len(report["canonical_id_conflicts"]) == 1
    assert report["quality_status"] == "conflicts_detected"


def test_quality_report_is_deterministic_and_reports_coverage():
    records = [
        _match("one", "provider-a"),
        _match("two", "provider-b", kickoff=KICKOFF + timedelta(days=7)),
    ]
    first = build_match_quality_report(records)
    second = build_match_quality_report(reversed(records))

    assert first == second
    assert first["records_by_competition"] == {"Premier Division": 2}
    assert first["records_by_source"] == {"provider-a": 1, "provider-b": 1}
    assert first["quality_status"] == "no_conflicts_detected"
