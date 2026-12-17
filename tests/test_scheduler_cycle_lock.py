from concurrent.futures import ThreadPoolExecutor

from omegaplus_engine.data.scheduler_cycle_lock import SchedulerCycleLock


def test_scheduler_cycle_lock_excludes_second_runner_until_release(tmp_path):
    path = tmp_path / "scheduler-lock.sqlite3"
    first = SchedulerCycleLock(path)
    second = SchedulerCycleLock(path)
    assert first.try_acquire() is True
    assert first.is_held is True
    assert second.try_acquire() is False
    first.release()
    assert first.is_held is False
    assert second.try_acquire() is True
    second.release()


def test_scheduler_cycle_lock_is_non_blocking_under_concurrent_attempts(tmp_path):
    path = tmp_path / "scheduler-lock.sqlite3"
    locks = [SchedulerCycleLock(path) for _ in range(8)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda lock: lock.try_acquire(), locks))
    assert sum(results) == 1
    for lock in locks:
        lock.release()


def test_scheduler_cycle_lock_release_is_idempotent(tmp_path):
    lock = SchedulerCycleLock(tmp_path / "scheduler-lock.sqlite3")
    lock.release()
    assert lock.try_acquire() is True
    lock.release()
    lock.release()
