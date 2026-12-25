from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from omegaplus_engine.data.fixture_store import CanonicalFixtureStore, FixtureRecord
from omegaplus_engine.data.data_acquisition_worker import run_reviewed_poll_cycle
from omegaplus_engine.data.reviewed_fixture_discovery import (
    FixtureDiscoverySnapshotStore, snapshot_recent_fixtures,
)

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def add_fixture(store, fixture_id="api-football:123", *, status="NS",
                retrieved=NOW - timedelta(minutes=2),
                kickoff=NOW + timedelta(hours=2)):
    return store.record_observation(FixtureRecord(
        fixture_id=fixture_id, kickoff_utc=kickoff, competition="League",
        home_team="Home", away_team="Away", status=status,
        source="api-football", retrieved_at_utc=retrieved,
    ))


def test_snapshot_persists_exact_recent_provider_identity(tmp_path):
    fixtures = CanonicalFixtureStore(tmp_path / "fixtures.sqlite")
    snapshots = FixtureDiscoverySnapshotStore(tmp_path / "snapshots.sqlite")
    add_fixture(fixtures)
    result = snapshot_recent_fixtures(
        fixture_store=fixtures, snapshot_store=snapshots, now=NOW
    )
    assert len(result.candidates) == 1
    assert result.candidates[0].provider_fixture_id == "123"
    assert result.candidates[0].discovery_snapshot_id == result.snapshot_id
    assert result.candidates[0].fixture_observation_id == 1
    assert result.candidates[0].observation_fingerprint.startswith("sha256:")
    assert result.observation_ids == (1,)
    assert len(result.content_sha256) == 64


@pytest.mark.parametrize("status", ["FT", "PST", "ABD", "CANC"])
def test_snapshot_excludes_non_active_fixtures(tmp_path, status):
    fixtures = CanonicalFixtureStore(tmp_path / "fixtures.sqlite")
    snapshots = FixtureDiscoverySnapshotStore(tmp_path / "snapshots.sqlite")
    add_fixture(fixtures, status=status)
    result = snapshot_recent_fixtures(
        fixture_store=fixtures, snapshot_store=snapshots, now=NOW
    )
    assert result.candidates == ()


def test_snapshot_excludes_stale_observations_and_out_of_window_kickoffs(tmp_path):
    fixtures = CanonicalFixtureStore(tmp_path / "fixtures.sqlite")
    snapshots = FixtureDiscoverySnapshotStore(tmp_path / "snapshots.sqlite")
    add_fixture(fixtures, retrieved=NOW - timedelta(hours=1))
    add_fixture(fixtures, fixture_id="api-football:456",
                kickoff=NOW + timedelta(days=3))
    result = snapshot_recent_fixtures(
        fixture_store=fixtures, snapshot_store=snapshots, now=NOW
    )
    assert result.candidates == ()


def test_snapshot_rejects_non_allowlisted_source(tmp_path):
    snapshots = FixtureDiscoverySnapshotStore(tmp_path / "snapshots.sqlite")
    with pytest.raises(ValueError, match="not allowlisted"):
        snapshots.append(source_id="unknown", captured_at_utc=NOW, items=[])



def test_supervisor_cycle_refreshes_persists_snapshots_then_dispatches(tmp_path):
    fixtures = CanonicalFixtureStore(tmp_path / "fixtures.sqlite")
    snapshots = FixtureDiscoverySnapshotStore(tmp_path / "snapshots.sqlite")

    class FakeClient:
        last_quota = {}

        def fetch_fixtures(self, date, *, timezone_name):
            assert date == "2026-12-21"
            assert timezone_name == "Africa/Lagos"
            return [{
                "fixture": {
                    "id": 987,
                    "date": "2026-12-21T14:00:00+00:00",
                    "status": {"short": "NS"},
                },
                "league": {"name": "Test League"},
                "teams": {
                    "home": {"name": "Home FC"},
                    "away": {"name": "Away FC"},
                },
            }]

    class FakeWorker:
        def __init__(self):
            self.received = None

        def run_once(self, candidates):
            self.received = tuple(candidates)
            return SimpleNamespace(
                status="batch_processed", dispatched=0, skipped=1, error_code=None,
            )

    worker = FakeWorker()
    result = run_reviewed_poll_cycle(
        enabled=True, client=FakeClient(), fixture_store=fixtures,
        snapshot_store=snapshots, worker=worker, now=NOW,
    )

    assert result["status"] == "batch_processed"
    assert result["fixtures_received"] == 1
    assert result["snapshot_candidates"] == 1
    assert result["dispatched"] == 0
    assert worker.received[0].provider_fixture_id == "987"
    assert fixtures.observation_count() == 1
    assert len(fixtures.ingestion_runs()) == 1


def test_supervisor_cycle_is_inert_when_disabled():
    result = run_reviewed_poll_cycle(
        enabled=False, client=None, fixture_store=None, snapshot_store=None,
        worker=None, now=NOW,
    )
    assert result == {
        "status": "disabled_by_configuration", "dispatched": 0, "skipped": 0,
    }


def test_supervisor_cycle_rejects_naive_clock():
    with pytest.raises(ValueError, match="timezone-aware"):
        run_reviewed_poll_cycle(
            enabled=True, client=None, fixture_store=None, snapshot_store=None,
            worker=None, now=datetime(2026, 12, 21, 12, 0),
        )
