from dataclasses import dataclass
from pathlib import Path

import pytest

from omegaplus_engine.data.scheduler_deployment import SchedulerDeploymentReadiness
from omegaplus_engine.data.scheduler_cycle_lock import SchedulerCycleLock
from omegaplus_engine.data.scheduler_observability import SchedulerHealthStore
from omegaplus_engine.data.tenant_scheduler_service import SchedulerServiceReport
from omegaplus_engine.data.scheduler_runtime import TenantSchedulerRuntime


@dataclass
class FakeRunner:
    cycle_lock: object
    health_store: object


@dataclass
class FakeService:
    runner: FakeRunner
    result: SchedulerServiceReport
    called: bool = False

    def run_forever(self, stop_signal):
        self.called = True
        return self.result


class FakeStop:
    def is_set(self):
        return True

    def wait(self, timeout=None):
        return True


class FakePreflight:
    def __init__(self, lock_path, health_path, *, fail=False):
        self.lock_database = Path(lock_path)
        self.health_database = Path(health_path)
        self.fail = fail
        self.called = False

    def check(self):
        self.called = True
        if self.fail:
            raise RuntimeError("storage preflight failed")
        return SchedulerDeploymentReadiness(
            ready=True, storage_root=str(self.lock_database.parent),
            lock_database=str(self.lock_database), health_database=str(self.health_database),
            available_bytes=1000, required_free_bytes=1,
            checks=("test",), limitations=("single-host",),
        )


def report():
    return SchedulerServiceReport(
        started_at_utc="2026-01-01T00:00:00Z",
        stopped_at_utc="2026-01-01T00:00:01Z",
        cycles_completed=1, cycles_partial=0, cycles_failed=0,
        lock_contentions=0, total_jobs_dispatched=2,
        last_error_code=None, elapsed_ms=1000,
    )


def build_runtime(tmp_path, *, preflight_failure=False):
    root = tmp_path / "runtime"
    root.mkdir()
    lock_path = root / "lock.sqlite3"
    health_path = root / "health.sqlite3"
    lock = SchedulerCycleLock(lock_path)
    health = SchedulerHealthStore(health_path)
    service = FakeService(FakeRunner(lock, health), report())
    preflight = FakePreflight(lock_path, health_path, fail=preflight_failure)
    return TenantSchedulerRuntime(preflight, service, health), preflight, service, lock, health


def test_runtime_preflights_then_runs_and_closes_owned_resources(tmp_path):
    runtime, preflight, service, lock, health = build_runtime(tmp_path)
    result = runtime.run(FakeStop())
    assert preflight.called
    assert service.called
    assert result.readiness.ready
    assert result.service.total_jobs_dispatched == 2
    assert not lock.is_held
    with pytest.raises(Exception):
        health.health_snapshot()


def test_runtime_does_not_start_service_when_preflight_fails_and_still_cleans_up(tmp_path):
    runtime, preflight, service, lock, health = build_runtime(tmp_path, preflight_failure=True)
    with pytest.raises(RuntimeError, match="preflight failed"):
        runtime.run(FakeStop())
    assert preflight.called
    assert not service.called
    assert not lock.is_held
    with pytest.raises(Exception):
        health.health_snapshot()


def test_runtime_requires_cycle_lock(tmp_path):
    root = tmp_path / "runtime"
    root.mkdir()
    health = SchedulerHealthStore(root / "health.sqlite3")
    service = FakeService(FakeRunner(None, health), report())
    preflight = FakePreflight(root / "lock.sqlite3", root / "health.sqlite3")
    with pytest.raises(ValueError, match="cycle lock"):
        TenantSchedulerRuntime(preflight, service, health)
    health.close()


def test_runtime_rejects_mismatched_health_store(tmp_path):
    runtime, preflight, service, lock, health = build_runtime(tmp_path)
    other = SchedulerHealthStore(tmp_path / "other.sqlite3")
    with pytest.raises(ValueError, match="health store"):
        TenantSchedulerRuntime(preflight, service, other)
    other.close()
    health.close()
    lock.release()


def test_runtime_rejects_mismatched_lock_path(tmp_path):
    runtime, preflight, service, lock, health = build_runtime(tmp_path)
    preflight.lock_database = tmp_path / "different-lock.sqlite3"
    with pytest.raises(ValueError, match="cycle lock"):
        TenantSchedulerRuntime(preflight, service, health)
    health.close()
    lock.release()
