from datetime import date, datetime, timezone

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.v2_quality import audit_v2_dataset


def _row(
    match_id, *, competition="eng1", country="England", season="2024-25",
    match_date=date(2024, 8, 1), home="Home FC", away="Away FC",
    home_goals=2, away_goals=1, precision="date", licence="CC BY 4.0",
):
    kickoff = (
        datetime.combine(match_date, datetime.min.time(), tzinfo=timezone.utc)
        if precision == "timestamp" else None
    )
    return CanonicalMatchV2(
        match_id=match_id, competition_id=competition,
        competition_name="Example League", country=country, season=season,
        round=None, match_date=match_date, kickoff_utc=kickoff,
        date_precision=precision, home_team=home, away_team=away,
        home_goals=home_goals, away_goals=away_goals, source="wfd",
        retrieved_at_utc=datetime(2026, 12, 13, tzinfo=timezone.utc),
        upstream_source="Open source", upstream_source_url="https://example.org/match",
        upstream_licence=licence,
    )


def test_v2_quality_report_counts_coverage_dimensions_and_targets():
    rows = [
        _row("one", precision="date"),
        _row("two", competition="esp1", country="Spain", season="2023-24",
             match_date=date(2023, 9, 1), precision="timestamp", home="Barcelona",
             away="Real Madrid", home_goals=0, away_goals=0, licence="CC0"),
    ]
    report = audit_v2_dataset(rows)
    assert report.row_count == 2
    assert report.unique_match_ids == 2
    assert report.competition_count == 2
    assert report.country_count == 2
    assert report.season_count == 2
    assert report.team_count == 4
    assert report.date_only_count == 1
    assert report.timestamp_count == 1
    assert report.over_2_5_count == 1
    assert report.over_2_5_rate == 0.5
    assert report.earliest_match_date == date(2023, 9, 1)
    assert report.latest_match_date == date(2024, 8, 1)
    assert report.to_dict()["licence_counts"] == {"CC BY 4.0": 1, "CC0": 1}


def test_v2_quality_flags_same_day_duplicate_candidates_and_conflicting_scores():
    rows = [
        _row("first", home_goals=2, away_goals=1),
        _row("second", home=" home   fc ", away="AWAY FC", home_goals=1, away_goals=1,
             precision="timestamp"),
    ]
    report = audit_v2_dataset(rows)
    assert report.same_day_fixture_groups == 1
    assert report.conflicting_fixture_groups == 1
    assert report.has_score_conflicts


def test_v2_quality_counts_duplicate_ids_without_deduplicating():
    row = _row("same")
    report = audit_v2_dataset([row, row])
    assert report.row_count == 2
    assert report.unique_match_ids == 1
    assert report.duplicate_match_id_count == 1
    assert report.same_day_fixture_groups == 1


def test_v2_quality_empty_dataset_has_null_rates_and_dates():
    report = audit_v2_dataset([])
    assert report.row_count == 0
    assert report.over_2_5_rate is None
    assert report.earliest_match_date is None
    assert report.latest_match_date is None


def test_v2_quality_report_exposes_conflicting_fixture_records():
    rows = [
        _row("wfd-older", season="2016-17", home_goals=0, away_goals=2),
        _row("wfd-mismatched", season="2017-18", home_goals=2, away_goals=3),
    ]
    report = audit_v2_dataset(rows)
    assert report.conflicting_fixture_groups == 1
    assert report.to_dict()["conflicting_fixtures"] == [{
        "competition_id": "eng1",
        "match_date": "2024-08-01",
        "home_team": "Home FC",
        "away_team": "Away FC",
        "records": [
            {"match_id": "wfd-mismatched", "season": "2017-18", "round": None,
             "home_goals": 2, "away_goals": 3},
            {"match_id": "wfd-older", "season": "2016-17", "round": None,
             "home_goals": 0, "away_goals": 2},
        ],
    }]
