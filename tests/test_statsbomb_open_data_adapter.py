import json
from datetime import datetime, timezone
import pytest
from omegaplus_engine.data.adapters_statsbomb_open_data import load_statsbomb_open_data

def fixture(tmp_path):
    (tmp_path / "competitions.json").write_text(json.dumps([{
        "competition_id": 16, "season_id": 4, "competition_name": "Champions League",
        "season_name": "2018/2019", "match_available": "2020-01-01T12:00:00.000"
    }]))
    root = tmp_path / "matches"
    root.mkdir()
    (root / "16.json").write_text(json.dumps([{
        "match_id": 1001, "competition": {"competition_id": 16, "competition_name": "Champions League"},
        "season": {"season_id": 4, "season_name": "2018/2019"}, "match_date": "2019-02-12",
        "kick_off": "20:00:00.000", "home_team": {"home_team_name": "Home FC"},
        "away_team": {"away_team_name": "Away FC"}, "home_score": 2, "away_score": 1,
        "match_status": "available", "last_updated": "2019-02-13T10:00:00.000"
    }]))
    return tmp_path / "competitions.json", root

def test_does_not_treat_provider_update_as_result_publication(tmp_path):
    cp, root = fixture(tmp_path)
    row, = load_statsbomb_open_data(cp, root)
    assert row.kickoff_utc is None
    assert row.result_available_at_utc is None
    assert row.competition_match_available_raw == "2020-01-01T12:00:00.000"
    assert row.match_last_updated_raw == "2019-02-13T10:00:00.000"

def test_explicit_competition_timezone_converts_kickoff(tmp_path):
    cp, root = fixture(tmp_path)
    row, = load_statsbomb_open_data(cp, root, timezone_by_competition={16: "Europe/Madrid"})
    assert row.kickoff_utc == datetime(2019, 2, 12, 19, tzinfo=timezone.utc)
    assert row.result_available_at_utc is None
    assert row.match_last_updated_raw == "2019-02-13T10:00:00.000"

def test_rejects_non_available_match(tmp_path):
    cp, root = fixture(tmp_path)
    path = root / "16.json"
    data = json.loads(path.read_text())
    data[0]["match_status"] = "scheduled"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="only available"):
        load_statsbomb_open_data(cp, root)
