import sys

import pytest

from omegaplus_engine.strategy.external_process_supervisor import ProcessSupervisor


def test_external_supervisor_runs_argv_without_shell_and_returns_success():
    calls = []

    class Process:
        pid = 1234

        def __init__(self, *_args, **kwargs):
            calls.append(kwargs)
            self.returncode = 0

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            return self.returncode

    result = ProcessSupervisor(popen=Process).run(
        [sys.executable, "-c", "pass"], stop_requested=lambda: False,
    )
    assert result["state"] == "stopped"
    assert calls[0]["shell"] is False
    assert calls[0]["stdin"] is not None


def test_external_supervisor_stops_and_terminates_a_running_child():
    checks = {"count": 0}

    def stop_requested():
        checks["count"] += 1
        return checks["count"] >= 2

    result = ProcessSupervisor(
        poll_interval_seconds=0.01, graceful_shutdown_seconds=0.2,
    ).run(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stop_requested=stop_requested,
    )
    assert result["state"] == "stopped"
    assert result["reason"] == "stop_requested"
    assert result["history"][-1]["state"] == "stopped"


def test_external_supervisor_renews_lease_and_rejects_unhealthy_process():
    heartbeats = []
    result = ProcessSupervisor(
        max_restarts=0, poll_interval_seconds=0.01, graceful_shutdown_seconds=0.2,
    ).run(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stop_requested=lambda: False,
        health_check=lambda _pid: False,
        heartbeat=lambda: heartbeats.append("renewed"),
    )
    assert result["state"] == "terminal_failure"
    assert result["reason"] == "health_check_failed"
    assert len(heartbeats) == 1


def test_external_supervisor_validates_argv_and_callbacks():
    supervisor = ProcessSupervisor()
    with pytest.raises(ValueError, match="argv"):
        supervisor.run("python -c pass", stop_requested=lambda: False)
    with pytest.raises(ValueError, match="non-empty"):
        supervisor.run(["python", ""], stop_requested=lambda: False)
    with pytest.raises(ValueError, match="stop_requested"):
        supervisor.run(["python", "-c", "pass"], stop_requested=None)
