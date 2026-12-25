from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.coverage import season_label, summarize_season_coverage
from omegaplus_engine.data.ingest import MatchRecord


def record(match_id, month, source="provider-a", competition="League A"):
    kickoff = datetime(2025, month, 10, 15, tzinfo=timezone.utc)
    return MatchRecord(
        match_id=match_id,
        kickoff_utc=kickoff,
        competition=competition,
        home_team="Home",
        away_team="Away",
        home_goals=1,
        away_goals=1,
        source=source,
        retrieved_at_utc=datetime(2025, 12, 1, tzinfo=timezone.utc),
    )


def test_default_season_boundary_is_july():
    assert season_label(datetime(2025, 8, 1, tzinfo=timezone.utc)) == "2025-26"
    assert season_label(datetime(2025, 3, 1, tzinfo=timezone.utc)) == "2024-25"


def test_custom_season_start_month():
    assert season_label(datetime(2025, 4, 1, tzinfo=timezone.utc), 4) == "2025-26"


def test_invalid_season_start_month_is_rejected():
    with pytest.raises(ValueError, match="season_start_month"):
        season_label(datetime(2025, 4, 1, tzinfo=timezone.utc), 13)


def test_coverage_groups_by_competition_and_season_with_source_counts():
    report = summarize_season_coverage([
        record("a", 8),
        record("b", 9, "provider-b"),
        record("c", 3),
        record("d", 8, competition="League B"),
    ])
    assert [(item.competition, item.season, item.match_count) for item in report] == [
        ("League A", "2024-25", 1),
        ("League A", "2025-26", 2),
        ("League B", "2025-26", 1),
    ]
    assert report[1].source_counts == {"provider-a": 1, "provider-b": 1}
    assert report[1].first_kickoff.month == 8
    assert report[1].last_kickoff.month == 9


def test_empty_dataset_returns_empty_coverage():
    assert summarize_season_coverage([]) == ()
