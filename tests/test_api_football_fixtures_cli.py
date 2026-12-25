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


def test_fixture_cli_outputs_ingestion_and_database_quality_report(
    capsys, monkeypatch, tmp_path
):
    import json
    from datetime import datetime, timezone

    from omegaplus_engine.data import api_football_fixtures_cli as cli
    from omegaplus_engine.data.fixture_store import FixtureRecord

    class FakeClient:
        pass

    monkeypatch.setattr(cli, "ApiFootballClient", FakeClient)

    def fake_import(client, store, date, *, timezone_name):
        assert date == "2026-12-18"
        assert timezone_name == "Africa/Lagos"
        store.record_observation(FixtureRecord(
            fixture_id="provider:1",
            kickoff_utc=datetime(2026, 12, 18, 18, tzinfo=timezone.utc),
            competition="League",
            home_team="Home",
            away_team="Away",
            status="NS",
            source="test-provider",
            retrieved_at_utc=datetime(2026, 12, 18, 10, tzinfo=timezone.utc),
        ))
        return {
            "provider_fixtures_received": 1,
            "fixture_observations_persisted_or_reused": 1,
        }

    monkeypatch.setattr(cli, "import_fixture_observations", fake_import)
    result = cli.main([
        "--date", "2026-12-18", "--database", str(tmp_path / "fixtures.sqlite")
    ])
    assert result == 0
    output = json.loads(capsys.readouterr().out)
    assert output["ingestion"]["provider_fixtures_received"] == 1
    assert output["quality_audit"]["status"] == "clean"
    assert output["quality_audit"]["observations_audited"] == 1
    assert output["quality_audit"]["mutations_performed"] == 0
