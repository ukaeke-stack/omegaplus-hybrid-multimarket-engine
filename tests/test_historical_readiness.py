from datetime import date, datetime, timezone

import pytest

from omegaplus_engine.data.historical_readiness import audit_historical_data_readiness
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2


def _row(match_id, *, competition="eng1", season="2024-25", day=1,
         precision="timestamp", licence="CC BY 4.0", home="Home", away="Away",
         score=(2, 1)):
    kickoff = datetime(2024, 8, day, 15, tzinfo=timezone.utc) if precision == "timestamp" else None
    return CanonicalMatchV2(
        match_id=match_id, competition_id=competition, competition_name="League",
        country="England", season=season, round=None,
        match_date=date(2024, 8, day), kickoff_utc=kickoff,
        date_precision=precision, home_team=home, away_team=away,
        home_goals=score[0], away_goals=score[1], source="wfd",
        retrieved_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
        upstream_source="Upstream", upstream_source_url="https://example.org/match",
        upstream_licence=licence,
    )


def test_readiness_requires_explicit_coverage_and_licence_allowlist():
    rows = [_row("one"), _row("two", competition="esp1", season="2024-25", day=2)]
    report = audit_historical_data_readiness(
        rows,
        expected_competition_seasons=[("eng1", "2024-25"), ("esp1", "2024-25"), ("nga1", "2024")],
        approved_training_licences=["cc by 4.0"],
    )
    assert report["row_count"] == 2
    assert report["coverage_gap_count"] == 1
    assert report["coverage_gap_count"] == 1
    assert report["licence_review_required_rows"] == 0
    assert report["training_readiness"] is False
    assert report["model_training_authorized"] is False


def test_date_only_rows_are_counted_and_block_kickoff_ordered_readiness():
    report = audit_historical_data_readiness(
        [_row("one", precision="date")],
        approved_training_licences=["CC BY 4.0"],
    )
    assert report["date_only_rows"] == 1
    assert report["date_only_share"] == 1.0
    assert "date_only_rows_cannot_enter_kickoff_ordered_features" in report["blockers"]


def test_duplicate_and_conflicting_fixture_groups_are_reported():
    rows = [
        _row("one"),
        _row("two", score=(1, 0)),
        _row("one", day=2),
    ]
    report = audit_historical_data_readiness(rows, approved_training_licences=["CC BY 4.0"])
    assert report["duplicate_match_ids"] == ["one"]
    assert len(report["duplicate_fixture_groups"]) == 1
    assert len(report["conflicting_fixture_groups"]) == 1
    assert "duplicate_match_ids" in report["blockers"]


def test_clean_complete_timestamped_dataset_passes_screen_but_not_authorization():
    rows = [_row("one"), _row("two", day=2, competition="esp1")]
    report = audit_historical_data_readiness(
        rows,
        expected_competition_seasons=[("eng1", "2024-25"), ("esp1", "2024-25")],
        approved_training_licences=["CC BY 4.0"],
    )
    assert report["training_readiness"] is True
    assert report["blockers"] == []
    assert report["model_training_authorized"] is False
    assert report["production_authorized"] is False


@pytest.mark.parametrize("minimum", [0, -1, True, 1.5])
def test_invalid_minimum_row_threshold_is_rejected(minimum):
    with pytest.raises(ValueError):
        audit_historical_data_readiness([_row("one")], minimum_rows_per_competition_season=minimum)


def test_empty_records_are_rejected():
    with pytest.raises(ValueError, match="must not be empty"):
        audit_historical_data_readiness([])
