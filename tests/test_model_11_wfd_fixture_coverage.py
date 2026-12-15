import importlib.util
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "analyze_model_11_wfd_fixture_coverage.py"
_SPEC = importlib.util.spec_from_file_location("model_11_fixture_coverage", _SCRIPT)
_MODULE = importlib.util.module_from_spec(_SPEC)
assert _SPEC is not None and _SPEC.loader is not None
_SPEC.loader.exec_module(_MODULE)


def test_fixture_coverage_reports_home_away_and_team_counts():
    rows = [
        {"home_team": "A", "away_team": "B", "match_date": "2025-08-01"},
        {"home_team": "B", "away_team": "A", "match_date": "2025-08-08"},
        {"home_team": "A", "away_team": "C", "match_date": "2025-08-15"},
    ]
    result = _MODULE.summarize_fixture_coverage(rows)
    assert result["fixture_rows"] == 3
    assert result["team_count"] == 3
    assert result["date_min"] == "2025-08-01"
    assert result["date_max"] == "2025-08-15"
    teams = {x["team"]: x for x in result["teams"]}
    assert teams["A"]["home_fixtures"] == 2
    assert teams["A"]["away_fixtures"] == 1
    assert teams["C"]["total_fixtures"] == 1


def test_empty_coverage_is_explicit():
    result = _MODULE.summarize_fixture_coverage([])
    assert result["fixture_rows"] == 0
    assert result["team_count"] == 0
    assert result["team_fixture_count_min"] is None
