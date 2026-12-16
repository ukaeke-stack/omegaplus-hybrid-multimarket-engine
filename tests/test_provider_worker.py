import json
from datetime import datetime, timezone

from omegaplus_engine.data.adapters import CanonicalCsvAdapter
from omegaplus_engine.data.ingestion_ledger import ProviderIngestionLedger
from omegaplus_engine.data.worker import process_next_provider_run


HEADER = (
    "match_id,kickoff_utc,competition,home_team,away_team,home_goals,"
    "away_goals,source,retrieved_at_utc\n"
)
ROW = (
    "fixture-1,2025-08-01T15:00:00Z,NPFL,Home,Away,2,1,demo,"
    "2025-08-02T00:00:00Z\n"
)


def _setup(tmp_path, *, enabled=True):
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps([{
        "source_id": "demo",
        "provider_name": "Fixture CSV",
        "source_type": "public_dataset",
        "enabled": enabled,
        "training_approved": False,
        "commercial_approved": False,
    }]), encoding="utf-8")
    source = tmp_path / "matches.csv"
    source.write_text(HEADER + ROW, encoding="utf-8")
    return registry, source


def test_worker_claims_imports_and_completes_registered_adapter(tmp_path):
    registry, source = _setup(tmp_path)
    with ProviderIngestionLedger(tmp_path / "ledger.sqlite") as ledger:
        queued = ledger.enqueue(
            "demo", "batch:demo:2025-08", 
            now=datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc),
        )
        completed = process_next_provider_run(
            ledger,
            worker_id="worker-a",
            registry_path=registry,
            adapters={"demo": CanonicalCsvAdapter("demo", source)},
            output_root=tmp_path / "artifacts",
        )

        assert completed.status == "succeeded"
        assert completed.run_id == queued.run_id
        assert completed.result["row_count"] == 1
        assert len(completed.result["dataset_sha256"]) == 64
        assert len(completed.result["manifest_sha256"]) == 64
        assert len(completed.result["raw_source_sha256"]) == 64
        assert __import__("pathlib").Path(completed.result["raw_source_path"]).is_file()
        assert __import__("pathlib").Path(completed.result["raw_source_metadata_path"]).is_file()
        assert (tmp_path / "artifacts" / "demo" / queued.run_id / "attempt-001" / "normalized-matches.csv").is_file()
        assert [event["event_type"] for event in ledger.list_events(queued.run_id)] == [
            "enqueued", "claimed", "succeeded"
        ]


def test_worker_fails_closed_when_source_is_disabled(tmp_path):
    registry, source = _setup(tmp_path, enabled=False)
    with ProviderIngestionLedger(tmp_path / "ledger.sqlite") as ledger:
        queued = ledger.enqueue("demo", "batch:disabled")
        result = process_next_provider_run(
            ledger,
            worker_id="worker-a",
            registry_path=registry,
            adapters={"demo": CanonicalCsvAdapter("demo", source)},
            output_root=tmp_path / "artifacts",
        )
        assert result.status == "retry_wait"
        assert "disabled" in result.last_error
        assert not (tmp_path / "artifacts" / "demo" / queued.run_id).exists()


def test_worker_fails_closed_without_explicit_adapter(tmp_path):
    registry, _ = _setup(tmp_path)
    with ProviderIngestionLedger(tmp_path / "ledger.sqlite") as ledger:
        ledger.enqueue("demo", "batch:no-adapter")
        result = process_next_provider_run(
            ledger,
            worker_id="worker-a",
            registry_path=registry,
            adapters={},
            output_root=tmp_path / "artifacts",
        )
        assert result.status == "retry_wait"
        assert "no explicitly configured adapter" in result.last_error


def test_worker_does_not_process_when_queue_is_empty(tmp_path):
    registry, _ = _setup(tmp_path)
    with ProviderIngestionLedger(tmp_path / "ledger.sqlite") as ledger:
        result = process_next_provider_run(
            ledger,
            worker_id="worker-a",
            registry_path=registry,
            adapters={},
            output_root=tmp_path / "artifacts",
        )
    assert result is None


def test_worker_heartbeats_lease_during_long_adapter_call(tmp_path):
    import time

    registry, source = _setup(tmp_path)

    class SlowAdapter(CanonicalCsvAdapter):
        def fetch_matches(self):
            time.sleep(1.2)
            return super().fetch_matches()

    with ProviderIngestionLedger(tmp_path / "ledger.sqlite") as ledger:
        queued = ledger.enqueue("demo", "batch:slow")
        result = process_next_provider_run(
            ledger,
            worker_id="worker-slow",
            registry_path=registry,
            adapters={"demo": SlowAdapter("demo", source)},
            output_root=tmp_path / "artifacts",
            lease_seconds=1,
        )
        assert result.status == "succeeded"
        event_types = [event["event_type"] for event in ledger.list_events(queued.run_id)]
        assert "heartbeat" in event_types
