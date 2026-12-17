"""Bounded restart controller for cooperative in-process workers.

This is a lifecycle controller, not an OS process supervisor. It can restart a
worker factory after a returned/raised run, but cannot terminate a blocked
thread, isolate memory, or recover a process killed by the operating system.
"""
from __future__ import annotations

from typing import Callable


class WorkerSupervisor:
    """Run worker instances with bounded attempts and deterministic backoff."""

    def __init__(
        self,
        *,
        worker_factory: Callable[[], object],
        sleep: Callable[[float], object],
        max_restarts: int = 3,
        initial_backoff_seconds: float = 1.0,
        max_backoff_seconds: float = 30.0,
        on_state: Callable[[dict[str, object]], None] | None = None,
        lifecycle_store: object | None = None,
    ) -> None:
        if not callable(worker_factory):
            raise ValueError("worker_factory must be callable")
        if not callable(sleep):
            raise ValueError("sleep must be callable")
        if isinstance(max_restarts, bool) or not isinstance(max_restarts, int) or max_restarts < 0:
            raise ValueError("max_restarts must be a non-negative integer")
        for name, value in (
            ("initial_backoff_seconds", initial_backoff_seconds),
            ("max_backoff_seconds", max_backoff_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise ValueError(f"{name} must be positive")
        if initial_backoff_seconds > max_backoff_seconds:
            raise ValueError("initial_backoff_seconds cannot exceed max_backoff_seconds")
        if on_state is not None and not callable(on_state):
            raise ValueError("on_state must be callable")
        if lifecycle_store is not None and not callable(getattr(lifecycle_store, "record", None)):
            raise ValueError("lifecycle_store must provide a callable record method")
        self.worker_factory = worker_factory
        self.sleep = sleep
        self.max_restarts = max_restarts
        self.initial_backoff_seconds = float(initial_backoff_seconds)
        self.max_backoff_seconds = float(max_backoff_seconds)
        self.on_state = on_state
        self.lifecycle_store = lifecycle_store

    def run(self, *, max_cycles_per_attempt: int | None = None) -> dict[str, object]:
        attempts = 0
        restarts = 0
        history: list[dict[str, object]] = []
        state = "starting"

        def emit(next_state: str, **details: object) -> None:
            nonlocal state
            state = next_state
            snapshot = {"state": state, "attempt": attempts, "restarts": restarts, **details}
            history.append(snapshot)
            if self.lifecycle_store is not None:
                # Durable journal failures fail closed rather than silently losing lifecycle state.
                self.lifecycle_store.record(snapshot)
            if self.on_state is not None:
                try:
                    self.on_state(snapshot)
                except Exception:
                    # Lifecycle telemetry must not mask worker outcomes.
                    pass

        while True:
            attempts += 1
            emit("running")
            try:
                worker = self.worker_factory()
                result = worker.run(max_cycles=max_cycles_per_attempt)
                emit("stopped", result=result)
                return {
                    "state": "stopped", "attempts": attempts, "restarts": restarts,
                    "result": result, "history": history,
                }
            except Exception as exc:
                emit("failed", error=f"{type(exc).__name__}: {exc}")
                if restarts >= self.max_restarts:
                    emit("terminal_failure")
                    return {
                        "state": "terminal_failure", "attempts": attempts,
                        "restarts": restarts, "error": f"{type(exc).__name__}: {exc}",
                        "history": history,
                    }
                delay = min(
                    self.initial_backoff_seconds * (2 ** restarts),
                    self.max_backoff_seconds,
                )
                restarts += 1
                emit("backoff", delay_seconds=delay)
                self.sleep(delay)
