"""External OS-process supervisor for bounded worker execution.

Commands are launched as argv (never through a shell) in isolated process groups.
The parent process polls child liveness, performs optional health checks, renews
its lease while supervising, and enforces bounded graceful/forced shutdown.
This module does not configure a service manager or deploy production workers.
"""
from __future__ import annotations

import os
import signal
import subprocess
import time
from collections.abc import Callable, Sequence
from typing import Any


class ProcessSupervisor:
    """Supervise one external command with bounded restarts and process-group cleanup."""

    def __init__(
        self,
        *,
        popen: Callable[..., Any] = subprocess.Popen,
        monotonic: Callable[[], float] = time.monotonic,
        wait: Callable[[float], object] = time.sleep,
        poll_interval_seconds: float = 0.25,
        graceful_shutdown_seconds: float = 5.0,
        max_restarts: int = 3,
        initial_backoff_seconds: float = 1.0,
        max_backoff_seconds: float = 30.0,
    ) -> None:
        for name, value in (
            ("poll_interval_seconds", poll_interval_seconds),
            ("graceful_shutdown_seconds", graceful_shutdown_seconds),
            ("initial_backoff_seconds", initial_backoff_seconds),
            ("max_backoff_seconds", max_backoff_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise ValueError(f"{name} must be positive")
        if initial_backoff_seconds > max_backoff_seconds:
            raise ValueError("initial_backoff_seconds cannot exceed max_backoff_seconds")
        if isinstance(max_restarts, bool) or not isinstance(max_restarts, int) or max_restarts < 0:
            raise ValueError("max_restarts must be a non-negative integer")
        if not callable(popen) or not callable(monotonic) or not callable(wait):
            raise ValueError("popen, monotonic, and wait must be callable")
        self._popen = popen
        self._monotonic = monotonic
        self._wait = wait
        self.poll_interval_seconds = float(poll_interval_seconds)
        self.graceful_shutdown_seconds = float(graceful_shutdown_seconds)
        self.max_restarts = max_restarts
        self.initial_backoff_seconds = float(initial_backoff_seconds)
        self.max_backoff_seconds = float(max_backoff_seconds)

    @staticmethod
    def _validate_command(command: Sequence[str]) -> list[str]:
        if isinstance(command, (str, bytes)) or not isinstance(command, Sequence):
            raise ValueError("command must be a non-empty argv sequence")
        argv = list(command)
        if not argv or any(not isinstance(part, str) or not part for part in argv):
            raise ValueError("command must contain non-empty string arguments")
        return argv

    def _signal_process_group(self, process: Any, *, force: bool) -> None:
        if os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)
            except ProcessLookupError:
                pass
        elif force:
            process.kill()
        else:
            process.terminate()

    def _stop_process(self, process: Any) -> None:
        if process.poll() is not None:
            return
        self._signal_process_group(process, force=False)
        deadline = self._monotonic() + self.graceful_shutdown_seconds
        while process.poll() is None and self._monotonic() < deadline:
            self._wait(min(self.poll_interval_seconds, max(0.0, deadline - self._monotonic())))
        if process.poll() is None:
            self._signal_process_group(process, force=True)
        try:
            process.wait(timeout=self.graceful_shutdown_seconds)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    def run(
        self,
        command: Sequence[str],
        *,
        stop_requested: Callable[[], bool],
        health_check: Callable[[int], bool] | None = None,
        heartbeat: Callable[[], object] | None = None,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Run and monitor argv; never invokes a shell or logs environment values."""
        argv = self._validate_command(command)
        if not callable(stop_requested):
            raise ValueError("stop_requested must be callable")
        if health_check is not None and not callable(health_check):
            raise ValueError("health_check must be callable")
        if heartbeat is not None and not callable(heartbeat):
            raise ValueError("heartbeat must be callable")
        if cwd is not None and not isinstance(cwd, str):
            raise ValueError("cwd must be a path string")
        if env is not None and (
            not isinstance(env, dict)
            or any(not isinstance(k, str) or not isinstance(v, str) for k, v in env.items())
        ):
            raise ValueError("env must map strings to strings")

        attempts = 0
        restarts = 0
        history: list[dict[str, Any]] = []
        while True:
            if stop_requested():
                return {"state": "stopped", "attempts": attempts, "restarts": restarts,
                        "reason": "stop_requested", "history": history}
            attempts += 1
            process = self._popen(
                argv, cwd=cwd, env=env, shell=False, close_fds=True,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=(os.name == "posix"),
            )
            history.append({"state": "running", "attempt": attempts, "pid": process.pid})
            failure_reason: str | None = None
            while process.poll() is None:
                try:
                    should_stop = stop_requested()
                except Exception:
                    self._stop_process(process)
                    raise
                if should_stop:
                    self._stop_process(process)
                    history.append({"state": "stopped", "attempt": attempts})
                    return {"state": "stopped", "attempts": attempts, "restarts": restarts,
                            "reason": "stop_requested", "history": history}
                if heartbeat is not None:
                    try:
                        heartbeat()
                    except Exception:
                        failure_reason = "heartbeat_failed"
                        self._stop_process(process)
                        break
                if health_check is not None:
                    try:
                        healthy = health_check(process.pid)
                    except Exception:
                        healthy = False
                    if not healthy:
                        failure_reason = "health_check_failed"
                        self._stop_process(process)
                        break
                self._wait(self.poll_interval_seconds)

            return_code = process.poll()
            if failure_reason is None and return_code == 0:
                history.append({"state": "stopped", "attempt": attempts, "return_code": 0})
                return {"state": "stopped", "attempts": attempts, "restarts": restarts,
                        "return_code": 0, "history": history}
            if failure_reason is None:
                failure_reason = f"process_exit_{return_code}"
            history.append({"state": "failed", "attempt": attempts, "reason": failure_reason})
            if restarts >= self.max_restarts:
                history.append({"state": "terminal_failure", "attempt": attempts})
                return {"state": "terminal_failure", "attempts": attempts,
                        "restarts": restarts, "reason": failure_reason, "history": history}
            delay = min(self.initial_backoff_seconds * (2 ** restarts),
                        self.max_backoff_seconds)
            restarts += 1
            history.append({"state": "backoff", "attempt": attempts, "delay_seconds": delay})
            self._wait(delay)
