"""Trusted account discovery and bounded recurring-schedule dispatch cycles."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol, Sequence
from time import monotonic_ns

from .tenant_jobs import TenantJobQueueRouter, _utc
from .tenant_scheduler import TenantScheduleRouter
from .scheduler_cycle_lock import SchedulerCycleLock, SchedulerLeaseBusy
from .scheduler_observability import SchedulerHealthStore


class TrustedAccountDirectory(Protocol):
    """Server-side directory; implementations must return only active authorized tenants."""
    def list_active_account_ids(self, *, limit: int) -> Sequence[str]: ...


@dataclass(frozen=True, slots=True)
class AccountScheduleCycle:
    account_id: str
    materialized_occurrences: int
    dispatched_jobs: int
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class SchedulerCycleReport:
    started_at_utc: str
    accounts_seen: int
    accounts_succeeded: int
    accounts_failed: int
    occurrences_materialized: int
    jobs_dispatched: int
    account_results: tuple[AccountScheduleCycle, ...]


class TenantSchedulerRunner:
    """Orchestrate one bounded cycle from a trusted directory, never from client input."""

    def __init__(self, directory: TrustedAccountDirectory,
                 schedule_router: TenantScheduleRouter,
                 queue_router: TenantJobQueueRouter, *,
                 max_accounts_per_cycle: int = 500,
                 max_occurrences_per_account: int = 100,
                 max_dispatch_per_account: int = 100,
                 cycle_lock: SchedulerCycleLock | None = None,
                 health_store: SchedulerHealthStore | None = None) -> None:
        for name, value, upper in (
            ("max_accounts_per_cycle", max_accounts_per_cycle, 10000),
            ("max_occurrences_per_account", max_occurrences_per_account, 1000),
            ("max_dispatch_per_account", max_dispatch_per_account, 1000),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= upper:
                raise ValueError(f"{name} must be between 1 and {upper}")
        self.directory = directory
        self.schedule_router = schedule_router
        self.queue_router = queue_router
        self.max_accounts_per_cycle = max_accounts_per_cycle
        self.max_occurrences_per_account = max_occurrences_per_account
        self.max_dispatch_per_account = max_dispatch_per_account
        self.cycle_lock = cycle_lock
        self.health_store = health_store

    @staticmethod
    def _validate_accounts(values: Sequence[str], limit: int) -> tuple[str, ...]:
        if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
            raise ValueError("trusted directory must return a sequence of account IDs")
        if len(values) > limit:
            raise ValueError("trusted directory exceeded requested account limit")
        accounts: list[str] = []
        seen: set[str] = set()
        for account_id in values:
            if (not isinstance(account_id, str) or not account_id.strip() or
                    len(account_id) > 256 or any(ord(ch) < 32 for ch in account_id)):
                raise ValueError("trusted directory returned an invalid account ID")
            account = account_id.strip()
            if account in seen:
                raise ValueError("trusted directory returned duplicate account IDs")
            seen.add(account)
            accounts.append(account)
        return tuple(accounts)

    def run_once(self, *, now: datetime | None = None) -> SchedulerCycleReport:
        started = monotonic_ns()
        acquired = False
        if self.cycle_lock is not None:
            acquired = self.cycle_lock.try_acquire()
            if not acquired:
                if self.health_store is not None:
                    self.health_store.record_lock_contention(occurred_at=now)
                raise SchedulerLeaseBusy("another scheduler cycle is already running")
        try:
            report = self._run_cycle(now=now)
            if self.health_store is not None:
                self.health_store.record_cycle(
                    report, finished_at=now,
                    duration_ms=max(0, (monotonic_ns() - started) // 1_000_000),
                )
            return report
        except Exception as exc:
            if self.health_store is not None:
                self.health_store.record_cycle_failure(
                    type(exc).__name__.lower()[:80] or "scheduler_error",
                    occurred_at=now,
                    duration_ms=max(0, (monotonic_ns() - started) // 1_000_000),
                )
            raise
        finally:
            if acquired:
                self.cycle_lock.release()

    def _run_cycle(self, *, now: datetime | None = None) -> SchedulerCycleReport:
        moment = _utc(now or datetime.now(timezone.utc))
        accounts = self._validate_accounts(
            self.directory.list_active_account_ids(limit=self.max_accounts_per_cycle),
            self.max_accounts_per_cycle,
        )
        results: list[AccountScheduleCycle] = []
        for account_id in accounts:
            materialized = 0
            dispatched = 0
            try:
                store = self.schedule_router.open_account(account_id)
                materialized = store.materialize_due(
                    now=moment, max_occurrences=self.max_occurrences_per_account
                )
                dispatched = store.dispatch_outbox(
                    self.queue_router, limit=self.max_dispatch_per_account, now=moment
                )
                results.append(AccountScheduleCycle(account_id, materialized, dispatched))
            except Exception as exc:
                # Continue other tenants; do not expose exception text that may contain data.
                results.append(AccountScheduleCycle(
                    account_id, materialized, dispatched,
                    type(exc).__name__.lower()[:80] or "scheduler_error"
                ))
        succeeded = sum(item.error_code is None for item in results)
        return SchedulerCycleReport(
            started_at_utc=moment.isoformat(timespec="microseconds").replace("+00:00", "Z"),
            accounts_seen=len(accounts),
            accounts_succeeded=succeeded,
            accounts_failed=len(results) - succeeded,
            occurrences_materialized=sum(item.materialized_occurrences for item in results),
            jobs_dispatched=sum(item.dispatched_jobs for item in results),
            account_results=tuple(results),
        )
