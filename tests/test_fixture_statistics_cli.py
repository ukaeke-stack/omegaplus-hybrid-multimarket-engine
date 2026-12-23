from datetime import datetime, timezone
import json

from omegaplus_engine.data import fixture_statistics_cli
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.match_store import CanonicalMatchStore


def record(match_id, kickoff, retrieved=None):
    return MatchRecord(
        match_id=match_id,
        kickoff_utc=datetime.fromisoformat(kickoff),
        competition="Example League",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=2,
        away_goals=1,
        source="api-football",
        retrieved_at_utc=datetime.fromisoformat(retrieved or "2026-12-20T00:00:00+00:00"),
        sport_id="football",
    )


def create_match_db(path, rows):
    store = CanonicalMatchStore(path)
    for row in rows:
        store.record_observation(row)
    store.close()


def test_completed_fixture_ids_use_latest_results_and_local_calendar_date():
    observations = [
        {
            "match_id": "api-football:1",
            "kickoff_utc": "2026-12-18T23:30:00Z",
            "retrieved_at_utc": "2026-12-19T00:00:00Z",
            "source": "api-football",
        },
        {
            "match_id": "api-football:2",
            "kickoff_utc": "2026-12-19T00:30:00Z",
            "retrieved_at_utc": "2026-12-19T01:00:00Z",
            "source": "api-football",
        },
        {
            "match_id": "other-provider:3",
            "kickoff_utc": "2026-12-19T00:30:00Z",
            "retrieved_at_utc": "2026-12-19T01:00:00Z",
            "source": "other-provider",
        },
    ]
    ids, invalid = fixture_statistics_cli._completed_fixture_ids(
        observations,
        requested_date=datetime(2026, 12, 19).date(),
        timezone_name="Africa/Lagos",
    )
    assert ids == [1, 2]
    assert invalid == 0


def test_dry_run_needs_no_api_key_and_reports_bounded_batch(tmp_path, monkeypatch, capsys):
    database = tmp_path / "matches.sqlite"
    create_match_db(database, [
        record("api-football:101", "2026-12-18T23:30:00+00:00"),
        record("api-football:102", "2026-12-19T00:30:00+00:00"),
        record("api-football:103", "2026-12-19T01:30:00+00:00"),
    ])
    monkeypatch.delenv("APIFOOTBALL_KEY", raising=False)

    def forbidden_client():
        raise AssertionError("dry run must not initialize API-Football")

    monkeypatch.setattr(fixture_statistics_cli, "ApiFootballClient", forbidden_client)
    code = fixture_statistics_cli.main([
        "--date", "2026-12-19",
        "--timezone", "Africa/Lagos",
        "--match-database", str(database),
        "--statistics-database", str(tmp_path / "stats.sqlite"),
        "--offset", "1",
        "--limit", "1",
        "--dry-run",
    ])
    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert report["completed_fixture_ids_available"] == 3
    assert report["fixture_ids_selected"] == 1
    assert report["has_more"] is True
    assert report["dry_run"] is True
    assert report["statistics_import"]["provider_requests"] == 0


def test_empty_completed_results_does_not_require_provider_key(tmp_path, monkeypatch, capsys):
    database = tmp_path / "matches.sqlite"
    create_match_db(database, [])
    monkeypatch.delenv("APIFOOTBALL_KEY", raising=False)

    def forbidden_client():
        raise AssertionError("no fixtures means no provider client is needed")

    monkeypatch.setattr(fixture_statistics_cli, "ApiFootballClient", forbidden_client)
    code = fixture_statistics_cli.main([
        "--date", "2026-12-19",
        "--match-database", str(database),
        "--dry-run",
    ])
    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert report["completed_fixture_ids_available"] == 0
    assert report["fixture_ids_selected"] == 0


def test_cli_rejects_invalid_batch_bounds_before_provider_calls(tmp_path, monkeypatch, capsys):
    database = tmp_path / "matches.sqlite"
    create_match_db(database, [record("api-football:101", "2026-12-19T00:30:00+00:00")])

    def forbidden_client():
        raise AssertionError("invalid batch must not call provider")

    monkeypatch.setattr(fixture_statistics_cli, "ApiFootballClient", forbidden_client)
    code = fixture_statistics_cli.main([
        "--date", "2026-12-19",
        "--match-database", str(database),
        "--limit", "51",
    ])
    assert code == 2
    assert "limit must be between 1 and 50" in capsys.readouterr().err


def test_cli_rejects_invalid_timezone(tmp_path, monkeypatch, capsys):
    database = tmp_path / "matches.sqlite"
    create_match_db(database, [])

    code = fixture_statistics_cli.main([
        "--date", "2026-12-19",
        "--timezone", "Not/A_Real_Zone",
        "--match-database", str(database),
        "--dry-run",
    ])
    assert code == 2
    assert "timezone" in capsys.readouterr().err


def test_equal_time_conflicting_result_observations_are_rejected():
    observations = [
        {
            "match_id": "api-football:1",
            "kickoff_utc": "2026-12-19T00:30:00Z",
            "retrieved_at_utc": "2026-12-19T01:00:00Z",
            "source": "api-football",
            "observation_fingerprint": "sha256:first",
        },
        {
            "match_id": "api-football:1",
            "kickoff_utc": "2026-12-19T00:30:00Z",
            "retrieved_at_utc": "2026-12-19T01:00:00Z",
            "source": "api-football",
            "observation_fingerprint": "sha256:second",
        },
    ]
    import pytest

    with pytest.raises(ValueError, match="conflicting observations"):
        fixture_statistics_cli._completed_fixture_ids(
            observations,
            requested_date=datetime(2026, 12, 19).date(),
            timezone_name="Africa/Lagos",
        )


def test_cli_invokes_bounded_statistics_import_for_selected_completed_fixture(tmp_path, monkeypatch, capsys):
    database = tmp_path / "matches.sqlite"
    create_match_db(database, [
        record("api-football:101", "2026-12-19T00:30:00+00:00"),
    ])

    class FakeClient:
        def fetch_fixture_statistics(self, fixture_id, *, include_halves=False):
            assert fixture_id == 101
            assert include_halves is False
            return []

    monkeypatch.setattr(fixture_statistics_cli, "ApiFootballClient", FakeClient)
    authorization_file = tmp_path / "authorization.json"
    write_authorization(authorization_file)
    code = fixture_statistics_cli.main([
        "--date", "2026-12-19",
        "--match-database", str(database),
        "--statistics-database", str(tmp_path / "stats.sqlite"),
        "--authorization-file", str(authorization_file),
        "--limit", "1",
    ])
    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert report["statistics_import"]["provider_requests"] == 1
    assert report["statistics_import"]["fixtures_without_statistics"] == 1


def write_authorization(path, competitions=None):
    path.write_text(json.dumps({
        "source_name": "api-football",
        "approval_reference": "synthetic-test-approval",
        "rights_review_reference": "synthetic-test-review",
        "terms_version": "synthetic-test-terms",
        "effective_from_utc": "2026-12-01T00:00:00Z",
        "effective_until_utc": "2027-12-01T00:00:00Z",
        "approved_competitions": competitions or ["Example League"],
        "permitted_purposes": ["collection", "retention"],
        "reviewer_id": "test-reviewer",
        "reviewed_at_utc": "2026-11-30T00:00:00Z",
    }), encoding="utf-8")



def test_cli_refuses_unauthorized_competition_before_provider_call(tmp_path, monkeypatch, capsys):
    database = tmp_path / "matches.sqlite"
    create_match_db(database, [record("api-football:101", "2026-12-19T00:30:00+00:00")])
    authorization_file = tmp_path / "authorization.json"
    write_authorization(authorization_file, competitions=["Different League"])

    def forbidden_client():
        raise AssertionError("unauthorized fixture must not call provider")

    monkeypatch.setattr(fixture_statistics_cli, "ApiFootballClient", forbidden_client)
    code = fixture_statistics_cli.main([
        "--date", "2026-12-19", "--match-database", str(database),
        "--statistics-database", str(tmp_path / "stats.sqlite"),
        "--authorization-file", str(authorization_file), "--limit", "1",
    ])
    assert code == 2
    assert "outside the approved rights scope" in capsys.readouterr().err


def test_cli_requires_authorization_for_non_dry_run_collection(tmp_path, monkeypatch, capsys):
    database = tmp_path / "matches.sqlite"
    create_match_db(database, [record("api-football:101", "2026-12-19T00:30:00+00:00")])
    code = fixture_statistics_cli.main([
        "--date", "2026-12-19", "--match-database", str(database),
        "--statistics-database", str(tmp_path / "stats.sqlite"), "--limit", "1",
    ])
    assert code == 2
    assert "authorization-file is required" in capsys.readouterr().err
