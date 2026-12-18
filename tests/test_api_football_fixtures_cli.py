from omegaplus_engine.data.api_football_fixtures_cli import build_parser, main


def test_fixture_cli_requires_date():
    parser = build_parser()
    args = parser.parse_args(["--date", "2026-12-18"])
    assert args.date == "2026-12-18"
    assert args.timezone == "Africa/Lagos"
    assert args.database == "omegaplus-fixtures.sqlite"


def test_fixture_cli_missing_key_fails_without_leaking_credentials(capsys, monkeypatch):
    monkeypatch.delenv("APIFOOTBALL_KEY", raising=False)
    assert main(["--date", "2026-12-18"]) == 2
    output = capsys.readouterr()
    assert "APIFOOTBALL_KEY" in output.err
    assert "None" not in output.out
