from omegaplus_engine.data.api_football_fixtures_cli import build_parser, main


def test_fixture_cli_requires_date():
    parser = build_parser()
    args = parser.parse_args(["--date", "2026-12-18"])
    assert args.date == "2026-12-18"
    assert args.authorization_file is None
    assert args.timezone == "Africa/Lagos"
    assert args.database == "omegaplus-fixtures.sqlite"


def test_fixture_cli_missing_key_fails_without_leaking_credentials(capsys, monkeypatch):
    monkeypatch.delenv("APIFOOTBALL_KEY", raising=False)
    assert main(["--date", "2026-12-18"]) == 2
    output = capsys.readouterr()
    assert "authorization-file" in output.err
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

    def fake_import(client, store, date, *, timezone_name, authorization, entity_candidate_store=None, entity_mapping_store=None):
        assert authorization.source_name == "api-football"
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
            sport_id="football",
        ))
        return {
            "provider_fixtures_received": 1,
            "fixture_observations_persisted_or_reused": 1,
        }

    monkeypatch.setattr(cli, "import_fixture_observations", fake_import)
    authorization_file = tmp_path / "authorization.json"
    write_authorization(authorization_file)
    result = cli.main([
        "--date", "2026-12-18", "--database", str(tmp_path / "fixtures.sqlite"),
        "--authorization-file", str(authorization_file),
    ])
    assert result == 0
    output = json.loads(capsys.readouterr().out)
    assert output["ingestion"]["provider_fixtures_received"] == 1
    assert output["quality_audit"]["status"] == "clean"
    assert output["quality_audit"]["observations_audited"] == 1
    assert output["quality_audit"]["mutations_performed"] == 0


def write_authorization(path):
    import json
    path.write_text(json.dumps({
        "source_name": "api-football",
        "approval_reference": "synthetic-test-approval",
        "rights_review_reference": "synthetic-test-review",
        "terms_version": "synthetic-test-terms",
        "effective_from_utc": "2026-12-01T00:00:00Z",
        "effective_until_utc": "2027-12-01T00:00:00Z",
        "approved_competitions": ["*"],
        "permitted_purposes": ["collection", "retention"],
        "reviewer_id": "test-reviewer",
        "reviewed_at_utc": "2026-11-30T00:00:00Z",
    }), encoding="utf-8")

