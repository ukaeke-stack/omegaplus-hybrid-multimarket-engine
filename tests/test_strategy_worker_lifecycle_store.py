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


def test_run_lease_blocks_concurrent_supervisor_and_recovers_expired_run(tmp_path):
    import time

    path = str(tmp_path / "runs.sqlite")
    first = SQLiteWorkerLifecycleStore(path)
    acquired = first.acquire_run(
        run_id="recoverable", owner_token="owner-a", max_restarts=2,
        lease_seconds=0.02,
    )
    assert acquired == {"run_id": "recoverable", "attempts": 0, "restarts": 0}
    with pytest.raises(RuntimeError, match="already leased"):
        first.acquire_run(
            run_id="recoverable", owner_token="owner-b", max_restarts=2,
            lease_seconds=1,
        )
    first.transition_run(
        run_id="recoverable", owner_token="owner-a", state="running",
        attempts=1, restarts=0, lease_seconds=0.02,
    )
    time.sleep(0.03)
    recovered = first.acquire_run(
        run_id="recoverable", owner_token="owner-b", max_restarts=2,
        lease_seconds=1,
    )
    assert recovered == {"run_id": "recoverable", "attempts": 1, "restarts": 1}
    with pytest.raises(RuntimeError, match="lease was lost"):
        first.transition_run(
            run_id="recoverable", owner_token="owner-a", state="stopped",
            attempts=1, restarts=1,
        )
    first.transition_run(
        run_id="recoverable", owner_token="owner-b", state="stopped",
        attempts=2, restarts=1,
    )
    with pytest.raises(RuntimeError, match="already stopped"):
        first.acquire_run(
            run_id="recoverable", owner_token="owner-c", max_restarts=2,
        )
    first.close()


def test_supervisor_persists_restart_budget_and_requires_new_run_id_after_stop(tmp_path):
    path = str(tmp_path / "runs.sqlite")
    store = SQLiteWorkerLifecycleStore(path)
    result = WorkerSupervisor(
        worker_factory=SuccessfulWorker, sleep=lambda _delay: None,
        lifecycle_store=store,
    ).run(run_id="completed-run")
    assert result["state"] == "stopped"
    assert store.run_state("completed-run")["state"] == "stopped"
    with pytest.raises(RuntimeError, match="already stopped"):
        WorkerSupervisor(
            worker_factory=SuccessfulWorker, sleep=lambda _delay: None,
            lifecycle_store=store,
        ).run(run_id="completed-run")
    store.close()


def test_repeated_crash_recovery_exhausts_persisted_restart_budget(tmp_path):
    import time

    store = SQLiteWorkerLifecycleStore(str(tmp_path / "budget.sqlite"))
    store.acquire_run(run_id="bounded", owner_token="owner-1",
                      max_restarts=1, lease_seconds=0.01)
    store.transition_run(run_id="bounded", owner_token="owner-1",
                         state="running", attempts=1, restarts=1,
                         lease_seconds=0.01)
    time.sleep(0.02)
    with pytest.raises(RuntimeError, match="exhausted its restart budget"):
        store.acquire_run(run_id="bounded", owner_token="owner-2",
                          max_restarts=1, lease_seconds=1)
    assert store.run_state("bounded")["state"] == "terminal_failure"
    with pytest.raises(RuntimeError, match="already terminal_failure"):
        store.acquire_run(run_id="bounded", owner_token="owner-3",
                          max_restarts=1, lease_seconds=1)
    store.close()


def test_event_and_run_state_commit_atomically_on_lease_failure(tmp_path):
    store = SQLiteWorkerLifecycleStore(str(tmp_path / "atomic.sqlite"))
    store.acquire_run(run_id="atomic", owner_token="owner", max_restarts=1)
    before = len(store.list_events())
    with pytest.raises(RuntimeError, match="lease was lost"):
        store.transition_with_event(
            run_id="atomic", owner_token="stale-owner",
            snapshot={"state": "running", "attempt": 1, "restarts": 0},
        )
    assert len(store.list_events()) == before
    assert store.run_state("atomic")["state"] == "running"
    store.transition_with_event(
        run_id="atomic", owner_token="owner",
        snapshot={"state": "running", "attempt": 1, "restarts": 0},
    )
    assert store.latest()["state"] == "running"
    store.close()


def test_supervisor_journals_each_state_in_same_transaction_as_budget(tmp_path):
    store = SQLiteWorkerLifecycleStore(str(tmp_path / "supervisor-atomic.sqlite"))
    result = WorkerSupervisor(
        worker_factory=SuccessfulWorker, sleep=lambda _delay: None,
        lifecycle_store=store,
    ).run(run_id="atomic-supervisor")
    assert result["state"] == "stopped"
    assert [event["state"] for event in store.list_events()] == ["running", "stopped"]
    assert store.run_state("atomic-supervisor")["state"] == "stopped"
    store.close()


def test_lease_renewal_extends_live_lease_but_never_revives_expired_lease():
    store = SQLiteWorkerLifecycleStore()
    store.acquire_run(run_id="heartbeat", owner_token="owner", max_restarts=1,
                      lease_seconds=10, now=100)
    assert store.renew_lease(run_id="heartbeat", owner_token="owner",
                             lease_seconds=20, now=105) == 125
    assert store.run_state("heartbeat")["lease_expires_epoch"] == 125
    with pytest.raises(RuntimeError, match="lost or expired"):
        store.renew_lease(run_id="heartbeat", owner_token="owner",
                          lease_seconds=20, now=126)
    with pytest.raises(RuntimeError, match="lost or expired"):
        store.renew_lease(run_id="heartbeat", owner_token="stale-owner",
                          lease_seconds=20, now=110)
    store.close()


def test_atomic_transition_rejects_counter_regression():
    store = SQLiteWorkerLifecycleStore()
    store.acquire_run(run_id="monotonic", owner_token="owner", max_restarts=2)
    store.transition_with_event(
        run_id="monotonic", owner_token="owner",
        snapshot={"state": "running", "attempt": 2, "restarts": 1},
    )
    before = len(store.list_events())
    with pytest.raises(ValueError, match="cannot decrease"):
        store.transition_with_event(
            run_id="monotonic", owner_token="owner",
            snapshot={"state": "running", "attempt": 1, "restarts": 0},
        )
    assert len(store.list_events()) == before
    assert store.run_state("monotonic")["attempts"] == 2
    store.close()
