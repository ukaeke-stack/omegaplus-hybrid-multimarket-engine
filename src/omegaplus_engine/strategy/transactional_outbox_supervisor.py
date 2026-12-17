"""Bounded restart controller for cooperative in-process workers.

Persistent run IDs restore restart budgets after an expired lease. This is not
an OS process supervisor and cannot interrupt blocked worker code.
"""
from __future__ import annotations

from typing import Callable
from inspect import Parameter, signature
from uuid import uuid4


class WorkerSupervisor:
    """Run workers with bounded, optionally durable restart accounting."""

    def __init__(
        self, *, worker_factory: Callable[[], object], sleep: Callable[[float], object],
        max_restarts: int = 3, initial_backoff_seconds: float = 1.0,
        max_backoff_seconds: float = 30.0,
        on_state: Callable[[dict[str, object]], None] | None = None,
        lifecycle_store: object | None = None,
    ) -> None:
        if not callable(worker_factory) or not callable(sleep):
            raise ValueError("worker_factory and sleep must be callable")
        if isinstance(max_restarts, bool) or not isinstance(max_restarts, int) or max_restarts < 0:
            raise ValueError("max_restarts must be a non-negative integer")
        for name, value in (("initial_backoff_seconds", initial_backoff_seconds),
                            ("max_backoff_seconds", max_backoff_seconds)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise ValueError(f"{name} must be positive")
        if initial_backoff_seconds > max_backoff_seconds:
            raise ValueError("initial_backoff_seconds cannot exceed max_backoff_seconds")
        if on_state is not None and not callable(on_state):
            raise ValueError("on_state must be callable")
        if lifecycle_store is not None and not all(callable(getattr(lifecycle_store, name, None))
                for name in ("record", "acquire_run", "transition_with_event", "renew_lease")):
            raise ValueError("lifecycle_store must support durable run acquisition and transitions")
        self.worker_factory, self.sleep = worker_factory, sleep
        self.max_restarts = max_restarts
        self.initial_backoff_seconds = float(initial_backoff_seconds)
        self.max_backoff_seconds = float(max_backoff_seconds)
        self.on_state, self.lifecycle_store = on_state, lifecycle_store

    def run(
        self, *, max_cycles_per_attempt: int | None = None,
        run_id: str | None = None, lease_seconds: float = 3600.0,
    ) -> dict[str, object]:
        run_id = run_id or str(uuid4())
        owner_token = str(uuid4())
        attempts = 0
        restarts = 0
        if self.lifecycle_store is not None:
            recovered = self.lifecycle_store.acquire_run(
                run_id=run_id, owner_token=owner_token,
                max_restarts=self.max_restarts, lease_seconds=lease_seconds,
            )
            attempts, restarts = recovered["attempts"], recovered["restarts"]
        history: list[dict[str, object]] = []

        def emit(next_state: str, **details: object) -> None:
            snapshot = {"state": next_state, "attempt": max(attempts, 1),
                        "restarts": restarts, "run_id": run_id, **details}
            history.append(snapshot)
            if self.lifecycle_store is not None:
                # Journal first, then update the recoverable budget under the lease.
                journal_snapshot = {k: v for k, v in snapshot.items() if k != "run_id"}
                self.lifecycle_store.transition_with_event(
                    run_id=run_id, owner_token=owner_token,
                    snapshot=journal_snapshot, lease_seconds=lease_seconds,
                )
            if self.on_state is not None:
                try:
                    self.on_state(snapshot)
                except Exception:
                    pass

        while True:
            attempts += 1
            emit("running")
            try:
                worker = self.worker_factory()
                run_method = worker.run
                if self.lifecycle_store is not None:
                    def heartbeat() -> float:
                        return self.lifecycle_store.renew_lease(
                            run_id=run_id, owner_token=owner_token,
                            lease_seconds=lease_seconds,
                        )
                    parameters = signature(run_method).parameters.values()
                    supports_heartbeat = any(
                        parameter.name == "heartbeat" or parameter.kind == Parameter.VAR_KEYWORD
                        for parameter in parameters
                    )
                    if supports_heartbeat:
                        result = run_method(max_cycles=max_cycles_per_attempt, heartbeat=heartbeat)
                    else:
                        result = run_method(max_cycles=max_cycles_per_attempt)
                else:
                    result = run_method(max_cycles=max_cycles_per_attempt)
                emit("stopped", result=result)
                return {"state": "stopped", "run_id": run_id, "attempts": attempts,
                        "restarts": restarts, "result": result, "history": history}
            except Exception as exc:
                emit("failed", error=f"{type(exc).__name__}: {exc}")
                if restarts >= self.max_restarts:
                    emit("terminal_failure")
                    return {"state": "terminal_failure", "run_id": run_id,
                            "attempts": attempts, "restarts": restarts,
                            "error": f"{type(exc).__name__}: {exc}", "history": history}
                delay = min(self.initial_backoff_seconds * (2 ** restarts),
                            self.max_backoff_seconds)
                restarts += 1
                emit("backoff", delay_seconds=delay)
                self.sleep(delay)
