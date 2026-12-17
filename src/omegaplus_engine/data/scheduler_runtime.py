"""Controlled lifecycle wrapper for the tenant scheduler service."""
from __future__ import annotations

from dataclasses import dataclass

from .scheduler_deployment import SchedulerDeploymentPreflight, SchedulerDeploymentReadiness
from .scheduler_observability import SchedulerHealthStore
from .tenant_scheduler_service import SchedulerServiceReport, StopSignal, TenantSchedulerServiceLoop


@dataclass(frozen=True, slots=True)
class SchedulerRuntimeReport:
    readiness: SchedulerDeploymentReadiness
    service: SchedulerServiceReport


class TenantSchedulerRuntime:
    """Run the scheduler only after storage preflight and close owned resources.

    The caller provisions the storage root and constructs the trusted directory,
    tenant routers, lock, health store and service loop. This class verifies that
    the lock/health stores are the exact files checked by preflight.
    """

    def __init__(self, preflight: SchedulerDeploymentPreflight,
                 service_loop: TenantSchedulerServiceLoop,
                 health_store: SchedulerHealthStore) -> None:
        runner = service_loop.runner
        cycle_lock = runner.cycle_lock
        if cycle_lock is None:
            raise ValueError("production scheduler runtime requires a cycle lock")
        if runner.health_store is not health_store:
            raise ValueError("runtime health store must be the runner's configured health store")
        if cycle_lock.path.resolve() != preflight.lock_database.resolve():
            raise ValueError("preflight lock database does not match configured cycle lock")
        if health_store.path.resolve() != preflight.health_database.resolve():
            raise ValueError("preflight health database does not match configured health store")
        self.preflight = preflight
        self.service_loop = service_loop
        self.health_store = health_store
        self.cycle_lock = cycle_lock

    def run(self, stop_signal: StopSignal) -> SchedulerRuntimeReport:
        """Preflight, run until stopped, then release/close resources exactly once."""
        try:
            readiness = self.preflight.check()
            if not readiness.ready:
                raise RuntimeError("scheduler deployment preflight did not report ready")
            service_report = self.service_loop.run_forever(stop_signal)
            return SchedulerRuntimeReport(readiness=readiness, service=service_report)
        finally:
            self.cycle_lock.release()
            self.health_store.close()
