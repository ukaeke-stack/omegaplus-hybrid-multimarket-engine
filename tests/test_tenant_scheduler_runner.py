from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.tenant_jobs import TenantJobQueueRouter
from omegaplus_engine.data.tenant_scheduler import TenantScheduleRouter
from omegaplus_engine.data.tenant_scheduler_runner import TenantSchedulerRunner


STAMP = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)


class Directory:
    def __init__(self, accounts):
        self.accounts = accounts
        self.requested_limit = None

    def list_active_account_ids(self, *, limit):
        self.requested_limit = limit
        return self.accounts


def test_runner_discovers_accounts_and_dispatches_due_schedules(tmp_path):
    directory = Directory(["account-a", "account-b"])
    schedules = TenantScheduleRouter(tmp_path / "schedules")
    queues = TenantJobQueueRouter(tmp_path / "queues")
    for account in directory.accounts:
        schedules.open_account(account).create(
            "refresh", {"scope": account}, interval_seconds=60,
            first_run_at_utc=STAMP, now=STAMP,
        )
    runner = TenantSchedulerRunner(directory, schedules, queues)
    report = runner.run_once(now=STAMP)
    assert directory.requested_limit == 500
    assert (report.accounts_seen, report.accounts_succeeded, report.accounts_failed) == (2, 2, 0)
    assert report.occurrences_materialized == report.jobs_dispatched == 2
    assert queues.open_account("account-a").claim(worker_id="w", now=STAMP).payload == {"scope": "account-a"}
    assert queues.open_account("account-b").claim(worker_id="w", now=STAMP).payload == {"scope": "account-b"}
    schedules.close()
    queues.close()


def test_runner_isolates_account_failure_and_continues(tmp_path):
    directory = Directory(["bad-account", "good-account"])
    schedules = TenantScheduleRouter(tmp_path / "schedules")
    queues = TenantJobQueueRouter(tmp_path / "queues")
    schedules.open_account("good-account").create(
        "refresh", {}, interval_seconds=60, first_run_at_utc=STAMP, now=STAMP,
    )

    class Router:
        def open_account(self, account_id):
            if account_id == "bad-account":
                raise PermissionError("sensitive detail should not leak")
            return schedules.open_account(account_id)

    report = TenantSchedulerRunner(directory, Router(), queues).run_once(now=STAMP)
    assert report.accounts_failed == 1
    assert report.accounts_succeeded == 1
    assert report.account_results[0].error_code == "permissionerror"
    assert report.jobs_dispatched == 1
    assert queues.open_account("good-account").claim(worker_id="w", now=STAMP) is not None
    schedules.close()
    queues.close()


@pytest.mark.parametrize("accounts", [
    "not-a-list",
    ["acct", "acct"],
    ["acct", ""],
    ["acct", "bad\naccount"],
])
def test_runner_rejects_invalid_directory_results(tmp_path, accounts):
    runner = TenantSchedulerRunner(
        Directory(accounts), TenantScheduleRouter(tmp_path / "s"),
        TenantJobQueueRouter(tmp_path / "q"), max_accounts_per_cycle=2,
    )
    with pytest.raises(ValueError):
        runner.run_once(now=STAMP)


def test_runner_rejects_directory_over_limit_and_unbounded_configuration(tmp_path):
    schedules = TenantScheduleRouter(tmp_path / "s")
    queues = TenantJobQueueRouter(tmp_path / "q")
    runner = TenantSchedulerRunner(Directory(["a", "b"]), schedules, queues,
                                   max_accounts_per_cycle=1)
    with pytest.raises(ValueError, match="exceeded"):
        runner.run_once(now=STAMP)
    with pytest.raises(ValueError, match="max_accounts_per_cycle"):
        TenantSchedulerRunner(Directory([]), schedules, queues, max_accounts_per_cycle=0)
    schedules.close()
    queues.close()


def test_runner_does_not_replay_future_schedule_early(tmp_path):
    schedules = TenantScheduleRouter(tmp_path / "s")
    queues = TenantJobQueueRouter(tmp_path / "q")
    schedules.open_account("acct").create(
        "refresh", {}, interval_seconds=60,
        first_run_at_utc=STAMP + timedelta(minutes=1), now=STAMP,
    )
    report = TenantSchedulerRunner(Directory(["acct"]), schedules, queues).run_once(now=STAMP)
    assert report.occurrences_materialized == 0
    assert report.jobs_dispatched == 0
    schedules.close()
    queues.close()


def test_runner_uses_cycle_lock_and_releases_it_after_cycle(tmp_path):
    from omegaplus_engine.data.scheduler_cycle_lock import (
        SchedulerCycleLock,
        SchedulerLeaseBusy,
    )

    lock_path = tmp_path / "runner-lock.sqlite3"
    runner_lock = SchedulerCycleLock(lock_path)
    competing_lock = SchedulerCycleLock(lock_path)
    schedules = TenantScheduleRouter(tmp_path / "schedules")
    queues = TenantJobQueueRouter(tmp_path / "queues")
    runner = TenantSchedulerRunner(
        Directory([]), schedules, queues, cycle_lock=runner_lock
    )
    assert runner.run_once(now=STAMP).accounts_seen == 0
    assert runner_lock.is_held is False
    assert competing_lock.try_acquire() is True
    competing_lock.release()

    assert runner_lock.try_acquire() is True
    with pytest.raises(SchedulerLeaseBusy):
        runner.run_once(now=STAMP)
    runner_lock.release()
    schedules.close()
    queues.close()


def test_runner_records_aggregate_health_and_lock_contention(tmp_path):
    from omegaplus_engine.data.scheduler_cycle_lock import SchedulerCycleLock
    from omegaplus_engine.data.scheduler_observability import SchedulerHealthStore

    schedules = TenantScheduleRouter(tmp_path / "schedules")
    queues = TenantJobQueueRouter(tmp_path / "queues")
    health = SchedulerHealthStore(tmp_path / "health.sqlite3")
    lock = SchedulerCycleLock(tmp_path / "cycle-lock.sqlite3")
    runner = TenantSchedulerRunner(
        Directory([]), schedules, queues, cycle_lock=lock, health_store=health
    )
    report = runner.run_once(now=STAMP)
    assert report.accounts_seen == 0
    assert health.health_snapshot(now=STAMP).status == "healthy"

    other = SchedulerCycleLock(tmp_path / "cycle-lock.sqlite3")
    assert other.try_acquire()
    from omegaplus_engine.data.scheduler_cycle_lock import SchedulerLeaseBusy
    with pytest.raises(SchedulerLeaseBusy):
        runner.run_once(now=STAMP + timedelta(minutes=1))
    snapshot = health.health_snapshot(now=STAMP + timedelta(minutes=2))
    assert snapshot.lock_contentions_in_window == 1
    assert snapshot.cycles_in_window == 1
    other.release()
    health.close()
    schedules.close()
    queues.close()


def test_runner_records_fatal_cycle_failure_without_exception_text(tmp_path):
    from omegaplus_engine.data.scheduler_observability import SchedulerHealthStore

    health = SchedulerHealthStore(tmp_path / "health.sqlite3")
    runner = TenantSchedulerRunner(
        Directory("invalid"), TenantScheduleRouter(tmp_path / "s"),
        TenantJobQueueRouter(tmp_path / "q"), health_store=health,
    )
    with pytest.raises(ValueError):
        runner.run_once(now=STAMP)
    snapshot = health.health_snapshot(now=STAMP + timedelta(seconds=1))
    assert snapshot.status == "degraded"
    assert snapshot.failed_cycles_in_window == 1
    health.close()
