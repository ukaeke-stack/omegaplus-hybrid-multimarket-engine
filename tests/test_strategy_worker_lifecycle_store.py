import sqlite3

import pytest

from omegaplus_engine.strategy.transactional_outbox_supervisor import WorkerSupervisor
from omegaplus_engine.strategy.worker_lifecycle_store import SQLiteWorkerLifecycleStore


class SuccessfulWorker:
    def run(self, *, max_cycles=None):
        return {"cycles": max_cycles or 1, "private_result": "not journaled"}


def test_lifecycle_store_persists_ordered_minimal_transitions(tmp_path):
    path = str(tmp_path / "lifecycle.sqlite")
    store = SQLiteWorkerLifecycleStore(path)
    supervisor = WorkerSupervisor(
        worker_factory=SuccessfulWorker,
        sleep=lambda _delay: None,
        lifecycle_store=store,
    )
    result = supervisor.run(max_cycles_per_attempt=2)
    assert result["state"] == "stopped"
    store.close()

    reopened = SQLiteWorkerLifecycleStore(path)
    events = reopened.list_events()
    assert [event["state"] for event in events] == ["running", "stopped"]
    assert events[-1]["details"] == {}
    assert "private_result" not in str(events)
    assert reopened.latest()["state"] == "stopped"
    reopened.close()


def test_lifecycle_store_records_failure_and_backoff(tmp_path):
    path = str(tmp_path / "lifecycle.sqlite")
    store = SQLiteWorkerLifecycleStore(path)
    outcomes = [RuntimeError("temporary"), None]

    class Worker:
        def run(self, *, max_cycles=None):
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return {"ok": True}

    result = WorkerSupervisor(
        worker_factory=Worker,
        sleep=lambda _delay: None,
        max_restarts=1,
        lifecycle_store=store,
    ).run()
    assert result["state"] == "stopped"
    events = store.list_events()
    assert [event["state"] for event in events] == ["running", "failed", "backoff", "running", "stopped"]
    assert events[1]["details"]["error"] == "RuntimeError: temporary"
    assert events[2]["details"]["delay_seconds"] == 1.0
    store.close()


def test_lifecycle_journal_rejects_update_and_delete(tmp_path):
    path = str(tmp_path / "lifecycle.sqlite")
    store = SQLiteWorkerLifecycleStore(path)
    store.record({"state": "running", "attempt": 1, "restarts": 0})
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute("UPDATE worker_lifecycle_events SET state='stopped'")
    store._db.rollback()
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute("DELETE FROM worker_lifecycle_events")
    store._db.rollback()
    store.close()


def test_lifecycle_store_validates_records_and_limits():
    store = SQLiteWorkerLifecycleStore()
    with pytest.raises(ValueError, match="unsupported lifecycle"):
        store.record({"state": "unknown", "attempt": 1, "restarts": 0})
    with pytest.raises(ValueError, match="attempt"):
        store.record({"state": "running", "attempt": 0, "restarts": 0})
    with pytest.raises(ValueError, match="limit"):
        store.list_events(limit=0)
    store.close()
