"""Supervised scheduled-discovery loop with graceful shutdown and bounded retry.

The process supervisor (systemd, Kubernetes, or equivalent) is responsible for
restarting the process after a crash. Durable provider leases and registries
make an interrupted tick recoverable after restart.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from threading import Event
from time import monotonic
from typing import Protocol


class StopSignal(Protocol):
    def is_set(self) -> bool: ...
    def wait(self, timeout: float | None = None) -> bool: ...


@dataclass(frozen=True, slots=True)
class SupervisorFailure:
    error_code: str
    consecutive_failures: int
    retry_delay_seconds: float


@dataclass(frozen=True, slots=True)
class SupervisorStats:
    completed_ticks: int
    failed_ticks: int
    consecutive_failures: int
    last_error_code: str | None


class ScheduledDiscoverySupervisor:
    """Run discovery ticks until stopped; never swallow failures silently."""

    def __init__(
        self,
        tick: Callable[[], object],
        *,
        interval_seconds: float,
        maximum_error_backoff_seconds: float = 900.0,
        on_failure: Callable[[SupervisorFailure], None] | None = None,
    ) -> None:
        if not callable(tick):
            raise ValueError("tick must be callable")
        if interval_seconds <= 0 or maximum_error_backoff_seconds <= 0:
            raise ValueError("supervisor intervals must be positive")
        self.tick = tick
        self.interval_seconds = float(interval_seconds)
        self.maximum_error_backoff_seconds = float(maximum_error_backoff_seconds)
        self.on_failure = on_failure

    def run(
        self,
        stop_signal: StopSignal,
        *,
        maximum_cycles: int | None = None,
    ) -> SupervisorStats:
        """Run until signalled or cycle-limited; wait is interruptible."""
        if maximum_cycles is not None and (
            isinstance(maximum_cycles, bool)
            or not isinstance(maximum_cycles, int)
            or maximum_cycles < 1
        ):
            raise ValueError("maximum_cycles must be a positive integer")
        completed = 0
        failed = 0
        consecutive = 0
        last_error: str | None = None

        while not stop_signal.is_set():
            if maximum_cycles is not None and completed + failed >= maximum_cycles:
                break
            started = monotonic()
            try:
                self.tick()
            except Exception as exc:
                failed += 1
                consecutive += 1
                last_error = type(exc).__name__[:80]
                delay = min(
                    self.interval_seconds * (2 ** min(consecutive - 1, 20)),
                    self.maximum_error_backoff_seconds,
                )
                if self.on_failure is not None:
                    self.on_failure(SupervisorFailure(last_error, consecutive, delay))
            else:
                completed += 1
                consecutive = 0
                last_error = None
                delay = self.interval_seconds

            elapsed = monotonic() - started
            stop_signal.wait(max(0.0, delay - elapsed))

        return SupervisorStats(completed, failed, consecutive, last_error)


def run_supervisor(
    tick: Callable[[], object],
    stop_signal: StopSignal,
    *,
    interval_seconds: float,
    maximum_error_backoff_seconds: float = 900.0,
    on_failure: Callable[[SupervisorFailure], None] | None = None,
) -> SupervisorStats:
    """Convenience entry point for a service main function."""
    return ScheduledDiscoverySupervisor(
        tick,
        interval_seconds=interval_seconds,
        maximum_error_backoff_seconds=maximum_error_backoff_seconds,
        on_failure=on_failure,
    ).run(stop_signal)
