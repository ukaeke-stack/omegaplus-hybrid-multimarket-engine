import importlib.util
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "profile_football_charts_archive.py"
SPEC = importlib.util.spec_from_file_location("profile_football_charts_archive", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


HEADER = (
    "league,league_name,country,season,match_date,kickoff_utc,home_team,away_team,"
    "home_goals,away_goals,total_goals,ft_result,ht_result,all_goal_times\n"
)


def test_profile_reports_competition_coverage_and_over25_descriptive_rate(tmp_path):
    source = tmp_path / "archive.csv"
    source.write_text(
        HEADER
        + "eng1,Premier League,England,2024-2025,2025-01-01,2025-01-01T15:00:00Z,Arsenal,Chelsea,2,1,3,2:1,1:0,\n"
        + "eng1,Premier League,England,2024-2025,2025-01-02,,Liverpool,Everton,0,0,0,0:0,0:0,\n",
        encoding="utf-8",
    )
    report = MODULE.profile_archive(source)
    assert report["totals"]["rows"] == 2
    assert report["totals"]["kickoff_valid"] == 1
    assert report["totals"]["score_valid"] == 2
    assert report["totals"]["over_2_5"] == 1
    assert report["totals"]["over_2_5_base_rate"] == 0.5
    competition = report["competition_coverage"][0]
    assert competition["league_name"] == "Premier League"
    assert competition["matches"] == 2
    assert competition["season_count"] == 1
    assert report["strict_training_eligible_rows"] == 0


def test_profile_rejects_missing_required_columns(tmp_path):
    source = tmp_path / "bad.csv"
    source.write_text("league,country\neng1,England\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing required columns"):
        MODULE.profile_archive(source)


def test_profile_rejects_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        MODULE.profile_archive(tmp_path / "missing.csv")


def test_profile_quarantines_all_rows_for_duplicate_fixture_keys(tmp_path):
    source = tmp_path / "duplicates.csv"
    source.write_text(
        HEADER
        + "eng1,Premier League,England,2024-2025,2025-01-01,2025-01-01T15:00:00Z,Arsenal,Chelsea,2,1,3,2:1,1:0,\n"
        + "eng1,Premier League,England,2024-2025,2025-01-01,2025-01-01T15:00:00Z,Arsenal,Chelsea,1,1,2,1:1,0:0,\n"
        + "esp1,La Liga,Spain,2024-2025,2025-01-02,2025-01-02T20:00:00Z,Real Madrid,Getafe,0,0,0,0:0,0:0,\n",
        encoding="utf-8",
    )
    report = MODULE.profile_archive(source)
    totals = report["totals"]
    assert totals["source_rows"] == 3
    assert totals["duplicate_fixture_keys_quarantined"] == 1
    assert totals["duplicate_rows_quarantined"] == 2
    assert totals["rows"] == 1
    assert totals["score_valid"] == 1
    assert totals["over_2_5"] == 0
