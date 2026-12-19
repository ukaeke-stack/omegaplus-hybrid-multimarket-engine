from datetime import datetime, timezone
import json

from omegaplus_engine.data.fixture_statistics_cli import main as statistics_cli_main
from omegaplus_engine.data.fixture_statistics import FixtureStatisticsStore
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.match_store import CanonicalMatchStore
from omegaplus_engine.data.results_backfill_worker import ResultsBackfillCursor
from omegaplus_engine.data.results_migration import migrate_legacy_results
from omegaplus_engine.data.statistics_worker import StatisticsBackfillWorker


NOW = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)


def migrated_results_database(tmp_path):
    legacy_matches = tmp_path / "legacy-matches.sqlite"
    legacy_scheduler = tmp_path / "legacy-scheduler.sqlite"
    destination = tmp_path / "transactional-results.sqlite"

    match_store = CanonicalMatchStore(legacy_matches)
    match_store.record_observation(MatchRecord(
        match_id="api-football:777",
        kickoff_utc=datetime(2026, 12, 18, 10, tzinfo=timezone.utc),
        competition="Example First Division",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=2,
        away_goals=1,
        source="api-football",
        retrieved_at_utc=datetime(2026, 12, 18, 13, tzinfo=timezone.utc),
    ))
    match_store.close()

    cursor = ResultsBackfillCursor(legacy_scheduler)
    cursor.initialize(
        start_date="2026-12-18", today=NOW.date(), now=NOW
    )
    result = migrate_legacy_results(
        match_database=legacy_matches,
        scheduler_database=legacy_scheduler,
        destination_database=destination,
        migration_id="statistics-consumer-compatibility",
        now=NOW,
    )
    assert result["status"] == "migrated"
    return destination, legacy_scheduler


def test_statistics_cli_dry_run_reads_migrated_canonical_results(
    tmp_path, monkeypatch, capsys
):
    destination, _ = migrated_results_database(tmp_path)
    monkeypatch.delenv("APIFOOTBALL_KEY", raising=False)

    def forbidden_client():
        raise AssertionError("dry-run compatibility test must not call API-Football")

    import omegaplus_engine.data.fixture_statistics_cli as cli_module
    monkeypatch.setattr(cli_module, "ApiFootballClient", forbidden_client)

    code = statistics_cli_main([
        "--date", "2026-12-18",
        "--timezone", "Africa/Lagos",
        "--match-database", str(destination),
        "--statistics-database", str(tmp_path / "statistics.sqlite"),
        "--dry-run",
    ])
    report = json.loads(capsys.readouterr().out)

    assert code == 0
    assert report["completed_fixture_ids_available"] == 1
    assert report["fixture_ids_selected"] == 1
    assert report["statistics_import"]["provider_requests"] == 0


def test_statistics_worker_collects_from_migrated_canonical_results(tmp_path):
    destination, scheduler = migrated_results_database(tmp_path)

    response = [
        {
            "team": {"id": 10, "name": "Home FC"},
            "statistics": [{"type": "Total Shots", "value": 14}],
        },
        {
            "team": {"id": 20, "name": "Away FC"},
            "statistics": [{"type": "Total Shots", "value": 9}],
        },
    ]

    class FakeClient:
        def __init__(self):
            self.calls = []

        def fetch_fixture_statistics(self, fixture_id, *, include_halves=False):
            self.calls.append((fixture_id, include_halves))
            return response

    client = FakeClient()
    worker = StatisticsBackfillWorker(
        match_database=destination,
        statistics_database=tmp_path / "statistics.sqlite",
        scheduler_database=scheduler,
        interval_seconds=1,
        lease_seconds=60,
        timezone_name="Africa/Lagos",
        client_factory=lambda: client,
        clock=lambda: NOW,
        heartbeat_interval_seconds=10,
        enabled=True,
    )

    result = worker.run_once()

    assert result.status == "complete"
    assert result.fixture_id == 777
    assert client.calls == [(777, False)]

    stats = FixtureStatisticsStore(tmp_path / "statistics.sqlite")
    snapshot = stats.latest_snapshot_for_fixture("api-football:777")
    stats.close()
    assert {row["team_id"] for row in snapshot} == {10, 20}
