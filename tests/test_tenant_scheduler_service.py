from types import SimpleNamespace

import pytest

from omegaplus_engine.data.scheduler_cycle_lock import SchedulerLeaseBusy
from omegaplus_engine.data.tenant_scheduler_service import TenantSchedulerServiceLoop


class StopAfterWaits:
    def __init__(self, waits):
        self.waits = waits
        self.delays = []
        self.stopped = False

    def is_set(self):
        return self.stopped

    def wait(self, timeout=None):
        self.delays.append(timeout)
        if len(self.delays) >= self.waits:
            self.stopped = True
            return True
        return False


class SequenceRunner:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def run_once(self):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def report(*, failed=0, jobs=0):
    return SimpleNamespace(accounts_failed=failed, jobs_dispatched=jobs)


def test_service_loop_runs_until_graceful_stop_and_counts_partial_cycles():
    runner = SequenceRunner([report(jobs=3), report(failed=1, jobs=2)])
    stop = StopAfterWaits(2)
    result = TenantSchedulerServiceLoop(runner, interval_seconds=20).run_forever(stop)
    assert runner.calls == 2
    assert result.cycles_completed == 2
    assert result.cycles_partial == 1
    assert result.cycles_failed == 0
    assert result.total_jobs_dispatched == 5
    assert stop.delays == [20.0, 20.0]


def test_service_loop_uses_bounded_exponential_backoff_then_resets():
    runner = SequenceRunner([
        RuntimeError("private exception text"),
        RuntimeError("private exception text"),
        report(jobs=1),
    ])
    stop = StopAfterWaits(3)
    result = TenantSchedulerServiceLoop(
        runner, interval_seconds=60, failure_backoff_seconds=5,
        max_failure_backoff_seconds=8,
    ).run_forever(stop)
    assert stop.delays == [5.0, 8.0, 60.0]
    assert result.cycles_failed == 2
    assert result.cycles_completed == 1
    assert result.last_error_code is None


def test_service_loop_counts_lock_contention_without_counting_failure():
    runner = SequenceRunner([SchedulerLeaseBusy("busy"), report()])
    stop = StopAfterWaits(2)
    result = TenantSchedulerServiceLoop(runner, interval_seconds=10).run_forever(stop)
    assert result.lock_contentions == 1
    assert result.cycles_failed == 0
    assert result.cycles_completed == 1


def test_service_loop_stops_without_running_when_stop_already_set():
    runner = SequenceRunner([report()])
    stop = StopAfterWaits(0)
    stop.stopped = True
    result = TenantSchedulerServiceLoop(runner).run_forever(stop)
    assert runner.calls == 0
    assert result.cycles_completed == 0


@pytest.mark.parametrize("kwargs", [
    {"interval_seconds": 0},
    {"failure_backoff_seconds": -1},
    {"max_failure_backoff_seconds": 0},
    {"failure_backoff_seconds": 10, "max_failure_backoff_seconds": 5},
])
def test_service_loop_rejects_invalid_cadence(kwargs):
    with pytest.raises(ValueError):
        TenantSchedulerServiceLoop(SequenceRunner([]), **kwargs)
