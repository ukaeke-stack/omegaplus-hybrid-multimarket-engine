from __future__ import annotations

import multiprocessing
from pathlib import Path
import time

import pytest

from omegaplus_engine.data.results_maintenance_lock import (
    maintenance_lock_path,
    results_maintenance_lock,
    shared_worker_operation,
)


def _hold_lock(scheduler, exclusive, entered, release):
    with results_maintenance_lock(scheduler, exclusive=exclusive):
        entered.set()
        release.wait(5)


def _try_enter(scheduler, exclusive, entered):
    with results_maintenance_lock(scheduler, exclusive=exclusive):
        entered.set()


def test_legacy_and_transactional_workers_share_scheduler_lock_path(tmp_path):
    scheduler = tmp_path / "scheduler.sqlite"
    assert maintenance_lock_path(scheduler) == maintenance_lock_path(
        Path(scheduler)
    )
    assert maintenance_lock_path(scheduler).name == "scheduler.sqlite.maintenance.lock"


def test_exclusive_maintenance_waits_for_active_worker_shared_lock(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    scheduler = str(tmp_path / "scheduler.sqlite")
    entered = ctx.Event()
    release = ctx.Event()
    worker = ctx.Process(target=_hold_lock, args=(scheduler, False, entered, release))
    worker.start()
    assert entered.wait(5)

    maintenance_entered = ctx.Event()
    maintenance = ctx.Process(
        target=_try_enter, args=(scheduler, True, maintenance_entered)
    )
    maintenance.start()
    time.sleep(0.15)
    assert not maintenance_entered.is_set()

    release.set()
    worker.join(5)
    maintenance.join(5)
    assert worker.exitcode == 0
    assert maintenance.exitcode == 0
    assert maintenance_entered.is_set()


def test_new_worker_cannot_enter_during_exclusive_maintenance(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    scheduler = str(tmp_path / "scheduler.sqlite")
    entered = ctx.Event()
    release = ctx.Event()
    maintenance = ctx.Process(target=_hold_lock, args=(scheduler, True, entered, release))
    maintenance.start()
    assert entered.wait(5)

    worker_entered = ctx.Event()
    worker = ctx.Process(target=_try_enter, args=(scheduler, False, worker_entered))
    worker.start()
    time.sleep(0.15)
    assert not worker_entered.is_set()

    release.set()
    maintenance.join(5)
    worker.join(5)
    assert maintenance.exitcode == 0
    assert worker.exitcode == 0
    assert worker_entered.is_set()


def test_lock_is_released_when_protected_operation_raises(tmp_path):
    scheduler = tmp_path / "scheduler.sqlite"
    with pytest.raises(RuntimeError, match="simulated worker failure"):
        with results_maintenance_lock(scheduler, exclusive=False):
            raise RuntimeError("simulated worker failure")

    with results_maintenance_lock(scheduler, exclusive=True, blocking=False):
        pass


def test_shared_worker_decorator_releases_lock_after_exception(tmp_path):
    scheduler = tmp_path / "scheduler.sqlite"

    class Worker:
        scheduler_database = scheduler

        @shared_worker_operation
        def run_once(self):
            raise RuntimeError("simulated provider or persistence failure")

    with pytest.raises(RuntimeError, match="simulated provider"):
        Worker().run_once()

    with results_maintenance_lock(scheduler, exclusive=True, blocking=False):
        pass


def test_memory_scheduler_database_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="file-backed"):
        maintenance_lock_path(":memory:")
