import json

from omegaplus_engine.reporting.research_cli import main


def test_research_over25_cli_publishes_to_sqlite_ledger(tmp_path, capsys):
    history = tmp_path / "history.csv"
    history.write_text(
        "match_id,kickoff_utc,competition,home_team,away_team,home_goals,away_goals,source,retrieved_at_utc,result_state\n"
        "h1,2026-11-01T15:00:00Z,Test League,Home FC,Away FC,2,1,reviewed-test-source,2026-11-01T17:00:00Z,final\n"
        "h2,2026-11-05T15:00:00Z,Test League,Away FC,Home FC,1,2,reviewed-test-source,2026-11-05T17:00:00Z,final\n"
        "h3,2026-11-10T15:00:00Z,Test League,Home FC,Other FC,3,0,reviewed-test-source,2026-11-10T17:00:00Z,final\n"
        "h4,2026-11-15T15:00:00Z,Test League,Other FC,Away FC,1,2,reviewed-test-source,2026-11-15T17:00:00Z,final\n",
        encoding="utf-8",
    )
    fixtures = tmp_path / "fixtures.json"
    fixtures.write_text(json.dumps([{
        "match_id": "future-1", "competition": "Test League",
        "home_team": "Home FC", "away_team": "Away FC",
        "kickoff_utc": "2026-12-20T15:00:00Z",
        "source_refs": ["https://fixtures.example.test/match/1"],
    }]), encoding="utf-8")
    manifest = tmp_path / "source-manifest.json"
    manifest.write_text(json.dumps({
        "rights_review_status": "approved",
        "permitted_use": ["research_forecasting"],
        "reviewed_at_utc": "2026-12-01T00:00:00Z",
        "sources": ["reviewed-test-source"],
    }), encoding="utf-8")
    database = tmp_path / "persistent" / "ledger.sqlite3"
    args = [
        "--history", str(history), "--fixtures", str(fixtures),
        "--source-manifest", str(manifest), "--database", str(database),
        "--fit-cutoff-utc", "2026-12-01T00:00:00Z",
        "--generated-at-utc", "2026-12-16T10:00:00Z", "--code-version", "test-build",
    ]
    assert main(args) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["status"] == "research_report_published_not_validated"
    assert first["production_eligible"] is False
    assert database.exists()
    assert main(args) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["report_id"] == first["report_id"]


def test_research_over25_cli_rejects_fixture_json_object(tmp_path, capsys):
    history = tmp_path / "history.csv"
    history.write_text(
        "match_id,kickoff_utc,competition,home_team,away_team,home_goals,away_goals,source,retrieved_at_utc\n"
        "h1,2026-11-01T15:00:00Z,Test League,Home FC,Away FC,2,1,test-source,2026-11-01T17:00:00Z\n",
        encoding="utf-8",
    )
    fixtures = tmp_path / "fixtures.json"
    fixtures.write_text("{}", encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}", encoding="utf-8")
    result = main([
        "--history", str(history), "--fixtures", str(fixtures),
        "--source-manifest", str(manifest), "--database", str(tmp_path / "ledger.sqlite3"),
        "--fit-cutoff-utc", "2026-12-01T00:00:00Z",
        "--generated-at-utc", "2026-12-16T10:00:00Z", "--code-version", "test-build",
    ])
    assert result == 2
    error = json.loads(capsys.readouterr().err)
    assert "root must be an array" in error["error"]
