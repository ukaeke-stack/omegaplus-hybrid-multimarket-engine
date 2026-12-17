import pytest

from omegaplus_engine.strategy.transactional_outbox_supervisor import WorkerSupervisor


class FakeWorker:
    def __init__(self, outcome):
        self.outcome = outcome

    def run(self, *, max_cycles=None):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return {"cycles": max_cycles or 1, "value": self.outcome}


def test_supervisor_restarts_after_worker_failure_then_stops():
    outcomes = [RuntimeError("worker exited"), "healthy"]
    delays = []
    states = []
    supervisor = WorkerSupervisor(
        worker_factory=lambda: FakeWorker(outcomes.pop(0)),
        sleep=delays.append,
        max_restarts=2,
        initial_backoff_seconds=0.5,
        max_backoff_seconds=2,
        on_state=states.append,
    )
    result = supervisor.run(max_cycles_per_attempt=4)
    assert result["state"] == "stopped"
    assert result["attempts"] == 2
    assert result["restarts"] == 1
    assert result["result"] == {"cycles": 4, "value": "healthy"}
    assert delays == [0.5]
    assert [item["state"] for item in states] == ["running", "failed", "backoff", "running", "stopped"]


def test_supervisor_uses_exponential_backoff_and_stops_at_restart_limit():
    delays = []
    supervisor = WorkerSupervisor(
        worker_factory=lambda: FakeWorker(RuntimeError("persistent")),
        sleep=delays.append,
        max_restarts=3,
        initial_backoff_seconds=1,
        max_backoff_seconds=2,
    )
    result = supervisor.run()
    assert result["state"] == "terminal_failure"
    assert result["attempts"] == 4
    assert result["restarts"] == 3
    assert delays == [1, 2, 2]
    assert result["history"][-1]["state"] == "terminal_failure"


def test_supervisor_isolates_state_sink_failure():
    supervisor = WorkerSupervisor(
        worker_factory=lambda: FakeWorker("ok"),
        sleep=lambda _delay: None,
        on_state=lambda _state: (_ for _ in ()).throw(RuntimeError("sink down")),
    )
    assert supervisor.run()["state"] == "stopped"


def test_supervisor_rejects_invalid_restart_policy():
    with pytest.raises(ValueError, match="max_restarts"):
        WorkerSupervisor(worker_factory=lambda: FakeWorker("ok"), sleep=lambda _delay: None, max_restarts=-1)
    with pytest.raises(ValueError, match="cannot exceed"):
        WorkerSupervisor(
            worker_factory=lambda: FakeWorker("ok"), sleep=lambda _delay: None,
            initial_backoff_seconds=3, max_backoff_seconds=2,
        )


def test_supervisor_supplies_cooperative_heartbeat_to_compatible_worker(tmp_path):
    from omegaplus_engine.strategy.worker_lifecycle_store import SQLiteWorkerLifecycleStore

    heartbeats = []

    class HeartbeatWorker:
        def run(self, *, max_cycles=None, heartbeat=None):
            assert callable(heartbeat)
            heartbeats.append(heartbeat())

    store = SQLiteWorkerLifecycleStore(str(tmp_path / "heartbeat.sqlite"))
    result = WorkerSupervisor(
        worker_factory=HeartbeatWorker, sleep=lambda _delay: None,
        lifecycle_store=store,
    ).run(run_id="heartbeat-enabled", lease_seconds=30)
    assert result["state"] == "stopped"
    assert len(heartbeats) == 1
    assert store.run_state("heartbeat-enabled")["state"] == "stopped"
    store.close()
