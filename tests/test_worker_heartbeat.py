from datetime import datetime, timedelta, timezone
import sqlite3
import time

import pytest

from omegaplus_engine.operations.worker_heartbeat import (
    WorkerHeartbeat,
    WorkerHeartbeatEmitter,
    WorkerHeartbeatStore,
)

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
CONFIG = {"results_enabled": True, "statistics_enabled": False}


def event(**changes):
    values = {
        "heartbeat_id": "instance-one:1",
        "worker_name": "data-acquisition-supervisor",
        "instance_id": "instance-one",
        "sequence": 1,
        "status": "running",
        "observed_at_utc": NOW,
        "started_at_utc": NOW,
        "heartbeat_interval_seconds": 30,
        "configuration": CONFIG,
    }
    values.update(changes)
    return WorkerHeartbeat(**values)


def test_append_only_heartbeat_and_snapshot_freshness(tmp_path):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    assert store.append(event()) is True
    result = store.snapshot(as_of_utc=NOW + timedelta(seconds=20))
    assert result["total"] == result["returned"] == 1
    item = result["items"][0]
    assert item["freshness_state"] == "fresh"
    assert item["configuration"] == CONFIG
    assert item["event_count"] == 1
    assert result["interpretation"].endswith("not_child_task_completion_or_provider_health")
    store.close()


def test_running_worker_becomes_stale_without_recent_heartbeat(tmp_path):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    store.append(event())
    result = store.snapshot(
        as_of_utc=NOW + timedelta(seconds=91),
        freshness_threshold_seconds=90,
    )
    assert result["items"][0]["freshness_state"] == "stale"
    store.close()


def test_future_heartbeat_is_clock_skew_not_fresh(tmp_path):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    store.append(event(observed_at_utc=NOW + timedelta(seconds=5)))
    result = store.snapshot(as_of_utc=NOW)
    assert result["items"][0]["freshness_state"] == "clock_skew"
    store.close()


@pytest.mark.parametrize("status", ["stopping", "stopped"])
def test_terminal_heartbeat_is_not_marked_stale(status, tmp_path):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    store.append(event(status="running"))
    store.append(event(
        heartbeat_id="instance-one:2", sequence=2, status=status,
        observed_at_utc=NOW + timedelta(seconds=1),
    ))
    result = store.snapshot(
        as_of_utc=NOW + timedelta(days=10),
        freshness_threshold_seconds=1,
    )
    assert result["items"][0]["status"] == status
    assert result["items"][0]["freshness_state"] == "terminal"
    store.close()


def test_duplicate_replay_is_idempotent_and_conflict_fails_closed(tmp_path):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    item = event()
    assert store.append(item) is True
    assert store.append(item) is False
    with pytest.raises(ValueError, match="conflicting"):
        store.append(event(status="stopping"))
    store.close()


def test_sequence_must_be_contiguous_and_first_status_running(tmp_path):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    with pytest.raises(ValueError, match="first worker heartbeat"):
        store.append(event(sequence=2, heartbeat_id="instance-one:2"))
    store.append(event())
    with pytest.raises(ValueError, match="increase by exactly one"):
        store.append(event(sequence=3, heartbeat_id="instance-one:3"))
    store.close()


def test_terminal_instance_cannot_return_to_running(tmp_path):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    store.append(event())
    store.append(event(
        heartbeat_id="instance-one:2", sequence=2, status="stopped",
        observed_at_utc=NOW + timedelta(seconds=1),
    ))
    with pytest.raises(ValueError, match="lifecycle transition"):
        store.append(event(
            heartbeat_id="instance-one:3", sequence=3,
            observed_at_utc=NOW + timedelta(seconds=2),
        ))
    store.close()


def test_append_only_triggers_reject_update_and_delete(tmp_path):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    store.append(event())
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute("UPDATE worker_heartbeat_events SET status='stopped'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute("DELETE FROM worker_heartbeat_events")
    store.close()


def test_emitter_produces_startup_periodic_and_terminal_events(tmp_path):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    emitter = WorkerHeartbeatEmitter(
        store, worker_name="data-acquisition-supervisor",
        heartbeat_interval_seconds=1, configuration=CONFIG,
        instance_id="emitter-instance",
    )
    emitter.start()
    time.sleep(1.1)
    emitter.stop()
    result = store.snapshot(as_of_utc=datetime.now(timezone.utc))
    item = result["items"][0]
    assert item["instance_id"] == "emitter-instance"
    assert item["status"] == "stopped"
    assert item["sequence"] >= 3
    assert item["event_count"] == item["sequence"]
    store.close()


def test_emitter_rejects_double_start(tmp_path):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    emitter = WorkerHeartbeatEmitter(
        store, worker_name="test-worker", heartbeat_interval_seconds=30,
    )
    emitter.start()
    with pytest.raises(RuntimeError, match="already been started"):
        emitter.start()
    emitter.stop()
    store.close()


def test_read_only_does_not_create_missing_database(tmp_path):
    path = tmp_path / "missing.sqlite"
    with pytest.raises(FileNotFoundError):
        WorkerHeartbeatStore(path, read_only=True)
    assert not path.exists()


def test_read_only_store_rejects_writes_and_preserves_database(tmp_path):
    path = tmp_path / "heartbeat.sqlite"
    writer = WorkerHeartbeatStore(path)
    writer.append(event())
    writer.close()
    before = path.read_bytes()
    reader = WorkerHeartbeatStore(path, read_only=True)
    assert reader.snapshot(as_of_utc=NOW)["total"] == 1
    with pytest.raises(PermissionError, match="read-only"):
        reader.append(event(heartbeat_id="second", instance_id="second", sequence=1))
    reader.close()
    assert path.read_bytes() == before


@pytest.mark.parametrize("field,value", [
    ("heartbeat_id", ""),
    ("worker_name", ""),
    ("instance_id", ""),
    ("sequence", True),
    ("sequence", 0),
    ("status", "healthy"),
    ("heartbeat_interval_seconds", 0),
])
def test_heartbeat_fields_are_validated(field, value):
    with pytest.raises((TypeError, ValueError)):
        event(**{field: value})


def test_heartbeat_requires_timezone_aware_timestamps():
    with pytest.raises(ValueError, match="timezone-aware"):
        event(observed_at_utc=datetime(2026, 12, 24, 12))


@pytest.mark.parametrize("configuration", [
    {"api_key": "secret"},
    {"results_enabled": "yes"},
    {"unknown_flag": True},
])
def test_configuration_is_allowlisted_and_boolean_only(configuration):
    with pytest.raises(ValueError, match="configuration"):
        event(configuration=configuration)


def test_configuration_is_snapshotted():
    config = dict(CONFIG)
    item = event(configuration=config)
    config["results_enabled"] = False
    assert item.configuration["results_enabled"] is True
    with pytest.raises(TypeError):
        item.configuration["results_enabled"] = False


@pytest.mark.parametrize("limit", [0, -1, True, 1.5, 201])
def test_snapshot_validates_limit(tmp_path, limit):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    with pytest.raises(ValueError, match="limit"):
        store.snapshot(limit=limit)
    store.close()


@pytest.mark.parametrize("threshold", [0, -1, True, 1.5])
def test_snapshot_validates_freshness_threshold(tmp_path, threshold):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    with pytest.raises(ValueError, match="freshness_threshold"):
        store.snapshot(freshness_threshold_seconds=threshold)
    store.close()


def test_snapshot_requires_timezone_aware_as_of(tmp_path):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    with pytest.raises(ValueError, match="timezone-aware"):
        store.snapshot(as_of_utc=datetime(2026, 12, 24, 12))
    store.close()


def test_stopping_instance_can_only_transition_to_stopped(tmp_path):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    store.append(event())
    store.append(event(
        heartbeat_id="instance-one:2", sequence=2, status="stopping",
        observed_at_utc=NOW + timedelta(seconds=1),
    ))
    with pytest.raises(ValueError, match="lifecycle transition"):
        store.append(event(
            heartbeat_id="instance-one:3", sequence=3, status="running",
            observed_at_utc=NOW + timedelta(seconds=2),
        ))
    store.append(event(
        heartbeat_id="instance-one:3", sequence=3, status="stopped",
        observed_at_utc=NOW + timedelta(seconds=2),
    ))
    store.close()


def test_worker_instance_configuration_and_interval_are_immutable(tmp_path):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    store.append(event())
    with pytest.raises(ValueError, match="configuration must remain constant"):
        store.append(event(
            heartbeat_id="instance-one:2", sequence=2,
            observed_at_utc=NOW + timedelta(seconds=1),
            configuration={"results_enabled": False},
        ))
    with pytest.raises(ValueError, match="heartbeat interval must remain constant"):
        store.append(event(
            heartbeat_id="instance-one:2", sequence=2,
            observed_at_utc=NOW + timedelta(seconds=1),
            heartbeat_interval_seconds=60,
        ))
    store.close()


def test_stopped_emitter_cannot_be_restarted(tmp_path):
    store = WorkerHeartbeatStore(tmp_path / "heartbeat.sqlite")
    emitter = WorkerHeartbeatEmitter(
        store, worker_name="test-worker", heartbeat_interval_seconds=30,
    )
    emitter.start()
    emitter.stop()
    with pytest.raises(RuntimeError, match="already been started"):
        emitter.start()
    emitter.stop()
    store.close()


def test_data_acquisition_supervisor_emits_heartbeat_and_terminal_state(tmp_path, monkeypatch):
    from omegaplus_engine.data import data_acquisition_worker

    scheduler_db = tmp_path / "scheduler.sqlite"
    monkeypatch.setenv("OMEGAPLUS_SCHEDULER_DB", str(scheduler_db))
    monkeypatch.setenv("OMEGAPLUS_MATCH_DB", str(tmp_path / "matches.sqlite"))
    monkeypatch.setenv("OMEGAPLUS_STATISTICS_DB", str(tmp_path / "statistics.sqlite"))
    monkeypatch.setenv("OMEGAPLUS_WORKER_HEARTBEAT_INTERVAL_SECONDS", "30")
    monkeypatch.setenv("OMEGAPLUS_RESULTS_BACKFILL_INTERVAL_SECONDS", "60")
    monkeypatch.setenv("OMEGAPLUS_STATISTICS_INTERVAL_SECONDS", "60")
    monkeypatch.setenv("OMEGAPLUS_API_FOOTBALL_RESULTS_BACKFILL_ENABLED", "false")
    monkeypatch.setenv("OMEGAPLUS_API_FOOTBALL_STATISTICS_ENABLED", "false")
    monkeypatch.setattr(data_acquisition_worker.signal, "signal", lambda *args: None)

    class FailingResultsWorker:
        def __init__(self, **kwargs):
            pass

        def run_once(self):
            raise RuntimeError("controlled supervisor exit")

    class IdleStatisticsWorker:
        def __init__(self, **kwargs):
            pass

    monkeypatch.setattr(data_acquisition_worker, "ResultsBackfillWorker", FailingResultsWorker)
    monkeypatch.setattr(data_acquisition_worker, "StatisticsBackfillWorker", IdleStatisticsWorker)

    with pytest.raises(RuntimeError, match="controlled supervisor exit"):
        data_acquisition_worker.main()

    reader = WorkerHeartbeatStore(scheduler_db, read_only=True)
    try:
        result = reader.snapshot(as_of_utc=datetime.now(timezone.utc))
    finally:
        reader.close()
    assert result["total"] == 1
    item = result["items"][0]
    assert item["worker_name"] == "data-acquisition-supervisor"
    assert item["status"] == "stopped"
    assert item["event_count"] == 3
    assert item["configuration"] == {
        "results_enabled": False,
        "statistics_enabled": False,
    }
