import json

from omegaplus_engine.reporting.cli import main


def finalized_report():
    return {
        "report_id": "daily-over25-2026-12-16-v1",
        "report_date_wat": "2026-12-16",
        "report_type": "omegaplus_over25",
        "published_at_utc": "2026-12-16T00:30:00Z",
        "source_manifest": {"fixture_capture": "capture-batch-001"},
        "selections": [{
            "selection_id": "selection-001",
            "match_id": "fixture-001",
            "competition": "Example Premier Division",
            "home_team": "Home FC",
            "away_team": "Away FC",
            "kickoff_utc": "2026-12-16T15:00:00Z",
            "market": "over_2_5",
            "selection": "Over 2.5 goals",
            "confidence_pct": 71.2,
            "source_refs": ["fixture-001-source-a", "fixture-001-source-b"],
        }],
    }


def test_cli_persists_finalized_report_and_retry_is_idempotent(tmp_path, capsys):
    source = tmp_path / "report.json"
    database = tmp_path / "state" / "performance.sqlite3"
    source.write_text(json.dumps(finalized_report()), encoding="utf-8")
    args = ["--input", str(source), "--database", str(database)]

    assert main(args) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["status"] == "report_published"
    assert database.is_file()

    assert main(args) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["status"] == "existing_report_reused"
    assert second["report_fingerprint"] == first["report_fingerprint"]


def test_cli_rejects_mutated_content_under_an_existing_report_id(tmp_path, capsys):
    source = tmp_path / "report.json"
    database = tmp_path / "performance.sqlite3"
    payload = finalized_report()
    source.write_text(json.dumps(payload), encoding="utf-8")
    args = ["--input", str(source), "--database", str(database)]

    assert main(args) == 0
    capsys.readouterr()

    payload["selections"][0]["confidence_pct"] = 99.0
    source.write_text(json.dumps(payload), encoding="utf-8")
    assert main(args) == 2
    error = json.loads(capsys.readouterr().err)
    assert error["status"] == "error"
    assert "different published content" in error["error"]


def test_cli_rejects_non_object_json(tmp_path, capsys):
    source = tmp_path / "report.json"
    database = tmp_path / "performance.sqlite3"
    source.write_text("[]", encoding="utf-8")

    assert main(["--input", str(source), "--database", str(database)]) == 2
    error = json.loads(capsys.readouterr().err)
    assert "root must be an object" in error["error"]
    assert not database.exists()
