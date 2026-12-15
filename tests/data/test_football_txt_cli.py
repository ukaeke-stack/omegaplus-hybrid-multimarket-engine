import json

from omegaplus_engine.data.football_txt_cli import main


def test_cli_writes_intermediate_json_without_timezone_conversion(tmp_path, capsys):
    source = tmp_path / "league.txt"
    output = tmp_path / "parsed.json"
    source.write_text(
        """= Sample League

# Date       Mon Jan 01 2024 - Tue Dec 31 2024 (365d)

  Mon Jan 01 2024
    16:30  Home FC v Away FC 2-1 (1-0)
""",
        encoding="utf-8",
    )
    assert main([
        "--input", str(source),
        "--source-id", "openfootball_world",
        "--source-path", "europe/sample/2024.txt",
        "--output", str(output),
    ]) == 0
    captured = capsys.readouterr()
    assert '"timezone_conversion": "not_performed"' in captured.out
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["parsed_match_count"] == 1
    assert payload["matches"][0]["kickoff_local"] == "2024-01-01T16:30"
    assert payload["matches"][0]["source_path"] == "europe/sample/2024.txt"


def test_cli_returns_error_for_missing_input(tmp_path, capsys):
    assert main([
        "--input", str(tmp_path / "missing.txt"),
        "--source-id", "openfootball_world",
    ]) == 2
    assert "parsing failed" in capsys.readouterr().err
