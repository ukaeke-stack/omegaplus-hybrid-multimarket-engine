import json

from omegaplus_engine.reporting.cli import main
from omegaplus_engine.reporting.performance_ledger import PredictionPerformanceLedger


def test_publish_report_cli_persists_report_and_is_idempotent(tmp_path, capsys):
    report = {
        "report_id": "cli-report-2026-12-16",
        "report_date_wat": "2026-12-16",
        "report_type": "omegaplus_over25",
        "published_at_utc": "2026-12-16T00:30:00Z",
        "source_manifest": {"fixtures": "reviewed-source"},
        "selections": [{
            "selection_id": "cli-selection-1",
            "match_id": "fixture-1",
            "competition": "Example Division",
            "home_team": "Home",
            "away_team": "Away",
            "kickoff_utc": "2026-12-16T15:00:00Z",
            "market": "over_2_5",
            "selection": "Over 2.5 goals",
            "confidence_pct": 70,
            "source_refs": ["fixture-source-1"],
        }],
    }
    input_path = tmp_path / "report.json"
    database = tmp_path / "persistent" / "ledger.sqlite3"
    input_path.write_text(json.dumps(report), encoding="utf-8")

    args = ["--input", str(input_path), "--database", str(database)]
    assert main(args) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["status"] == "report_published"
    assert database.exists()

    assert main(args) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["status"] == "existing_report_reused"

    ledger = PredictionPerformanceLedger(database)
    history = ledger.get_report_history("cli-report-2026-12-16")
    assert history["report"]["report_id"] == "cli-report-2026-12-16"


def test_publish_report_cli_rejects_non_object_json(tmp_path, capsys):
    input_path = tmp_path / "report.json"
    input_path.write_text("[]", encoding="utf-8")
    database = tmp_path / "ledger.sqlite3"

    assert main(["--input", str(input_path), "--database", str(database)]) == 2
    error = json.loads(capsys.readouterr().err)
    assert error["status"] == "error"
    assert "root must be an object" in error["error"]
