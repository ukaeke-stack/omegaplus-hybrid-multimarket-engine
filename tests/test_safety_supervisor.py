from datetime import datetime, timezone

import pytest

from omegaplus_engine.strategy.supervisor import SafetySupervisor

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


class RecordingWorker:
    def __init__(self, result=None, error=None, heartbeat_error=None):
        self.result = result or {"status": "idle", "worker_id": "worker-test"}
        self.error = error
        self.heartbeat_error = heartbeat_error
        self.heartbeats = []

    def heartbeat(self, *, now, status, detail=None):
        if self.heartbeat_error is not None and status == "degraded":
            raise self.heartbeat_error
        self.heartbeats.append({
            "now": now, "status": status, "detail": detail,
        })

    def process_one(self, *, now):
        if self.error is not None:
            raise self.error
        return self.result


def test_supervisor_records_active_then_idle_around_one_cycle():
    worker = RecordingWorker({
        "status": "committed", "operation_id": "op-123",
    })
    result = SafetySupervisor(worker).run_once(now=NOW)

    assert result["status"] == "committed"
    assert [item["status"] for item in worker.heartbeats] == ["active", "idle"]
    assert worker.heartbeats[0]["detail"] == {"phase": "cycle_started"}
    assert worker.heartbeats[1]["detail"] == {
        "phase": "cycle_completed",
        "result": "committed",
        "operation_id": "op-123",
    }


def test_supervisor_records_degraded_and_propagates_worker_failure():
    worker = RecordingWorker(error=RuntimeError("database unavailable"))

    with pytest.raises(RuntimeError, match="database unavailable"):
        SafetySupervisor(worker).run_once(now=NOW)

    assert [item["status"] for item in worker.heartbeats] == [
        "active", "degraded",
    ]
    assert worker.heartbeats[-1]["detail"]["error_type"] == "RuntimeError"


def test_supervisor_preserves_worker_error_when_degraded_heartbeat_fails():
    worker_error = RuntimeError("primary operation failed")
    worker = RecordingWorker(
        error=worker_error,
        heartbeat_error=OSError("heartbeat store unavailable"),
    )

    with pytest.raises(RuntimeError, match="primary operation failed") as caught:
        SafetySupervisor(worker).run_once(now=NOW)

    assert any("Unable to persist degraded heartbeat" in note
               for note in getattr(caught.value, "__notes__", []))


def test_supervisor_does_not_mark_cycle_idle_when_final_heartbeat_fails():
    worker = RecordingWorker()
    worker.heartbeat = lambda **kwargs: (
        (_ for _ in ()).throw(OSError("heartbeat write failed"))
        if kwargs["status"] == "idle" else None
    )

    with pytest.raises(OSError, match="heartbeat write failed"):
        SafetySupervisor(worker).run_once(now=NOW)
