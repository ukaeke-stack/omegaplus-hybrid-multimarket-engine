"""Graceful, bounded-cadence service loop for the tenant scheduler runner."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Event
from time import monotonic_ns
from typing import Protocol

from .scheduler_cycle_lock import SchedulerLeaseBusy
from .tenant_scheduler_runner import SchedulerCycleReport, TenantSchedulerRunner


class StopSignal(Protocol):
    def is_set(self) -> bool: ...
    def wait(self, timeout: float | None = None) -> bool: ...


@dataclass(frozen=True, slots=True)
class SchedulerServiceReport:
    started_at_utc: str
    stopped_at_utc: str
    cycles_completed: int
    cycles_partial: int
    cycles_failed: int
    lock_contentions: int
    total_jobs_dispatched: int
    last_error_code: str | None
    elapsed_ms: int


def _stamp_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


class TenantSchedulerServiceLoop:
    """Run scheduler cycles until a stop signal, with bounded exponential failure backoff.

    The loop does not create a process, install a cron job or manage deployment.
    A supervisor should own process restart and persistent storage lifecycle.
    """

    def __init__(self, runner: TenantSchedulerRunner, *,
                 interval_seconds: float = 60.0,
                 failure_backoff_seconds: float = 15.0,
                 max_failure_backoff_seconds: float = 900.0) -> None:
        for name, value in (
            ("interval_seconds", interval_seconds),
            ("failure_backoff_seconds", failure_backoff_seconds),
            ("max_failure_backoff_seconds", max_failure_backoff_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise ValueError(f"{name} must be a positive number")
        if failure_backoff_seconds > max_failure_backoff_seconds:
            raise ValueError("failure_backoff_seconds cannot exceed max_failure_backoff_seconds")
        self.runner = runner
        self.interval_seconds = float(interval_seconds)
        self.failure_backoff_seconds = float(failure_backoff_seconds)
        self.max_failure_backoff_seconds = float(max_failure_backoff_seconds)

    def run_forever(self, stop_signal: StopSignal | Event) -> SchedulerServiceReport:
        started_at = _stamp_now()
        started_ns = monotonic_ns()
        completed = partial = failed = contentions = dispatched = 0
        last_error: str | None = None
        backoff = self.failure_backoff_seconds

        while not stop_signal.is_set():
            delay = self.interval_seconds
            try:
                result: SchedulerCycleReport = self.runner.run_once()
                completed += 1
                dispatched += result.jobs_dispatched
                if result.accounts_failed:
                    partial += 1
                last_error = None
                backoff = self.failure_backoff_seconds
            except SchedulerLeaseBusy:
                contentions += 1
            except Exception as exc:
                failed += 1
                last_error = type(exc).__name__.lower()[:80] or "scheduler_error"
                delay = backoff
                backoff = min(backoff * 2, self.max_failure_backoff_seconds)

            if stop_signal.wait(delay):
                break

        return SchedulerServiceReport(
            started_at_utc=started_at,
            stopped_at_utc=_stamp_now(),
            cycles_completed=completed,
            cycles_partial=partial,
            cycles_failed=failed,
            lock_contentions=contentions,
            total_jobs_dispatched=dispatched,
            last_error_code=last_error,
            elapsed_ms=max(0, (monotonic_ns() - started_ns) // 1_000_000),
        )
