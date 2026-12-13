import json

from omegaplus_engine.data.cli import main


def test_cli_import_command_success(tmp_path, capsys):
    source = tmp_path / "matches.csv"
    source.write_text(
        "match_id,kickoff_utc,competition,home_team,away_team,home_goals,"
        "away_goals,source,retrieved_at_utc\n"
        "m1,2025-08-01T15:00:00Z,League,Home,Away,2,1,demo,"
        "2025-08-02T00:00:00Z\n",
        encoding="utf-8",
    )
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps([{
        "source_id": "demo",
        "provider_name": "Demo",
        "source_type": "public_dataset",
        "enabled": True,
    }]), encoding="utf-8")

    code = main([
        "--source-id", "demo", "--input", str(source),
        "--registry", str(registry), "--output", str(tmp_path / "artifacts"),
    ])
    output = capsys.readouterr().out
    assert code == 0
    assert "Imported 1 match records." in output
    assert (tmp_path / "artifacts" / "manifest.json").is_file()


def test_cli_reports_disabled_source_as_error(tmp_path, capsys):
    source = tmp_path / "matches.csv"
    source.write_text(
        "match_id,kickoff_utc,competition,home_team,away_team,home_goals,"
        "away_goals,source,retrieved_at_utc\n"
        "m1,2025-08-01T15:00:00Z,League,Home,Away,2,1,demo,"
        "2025-08-02T00:00:00Z\n",
        encoding="utf-8",
    )
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps([{
        "source_id": "demo",
        "provider_name": "Demo",
        "source_type": "public_dataset",
        "enabled": False,
    }]), encoding="utf-8")

    code = main([
        "--source-id", "demo", "--input", str(source),
        "--registry", str(registry), "--output", str(tmp_path / "artifacts"),
    ])
    assert code == 2
    assert "source is disabled" in capsys.readouterr().err
