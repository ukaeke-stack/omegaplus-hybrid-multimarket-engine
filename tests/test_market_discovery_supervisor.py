from omegaplus_engine.markets.supervisor import ScheduledDiscoverySupervisor


class StopAfterWaits:
    def __init__(self, count):
        self.remaining = count

    def is_set(self):
        return self.remaining <= 0

    def wait(self, timeout=None):
        self.remaining -= 1
        return self.remaining <= 0


def test_supervisor_retries_failures_with_bounded_exponential_backoff():
    calls = []
    failures = []

    def tick():
        calls.append(len(calls))
        if len(calls) < 3:
            raise TimeoutError("transient provider outage")

    supervisor = ScheduledDiscoverySupervisor(
        tick,
        interval_seconds=2,
        maximum_error_backoff_seconds=5,
        on_failure=failures.append,
    )
    stats = supervisor.run(StopAfterWaits(3), maximum_cycles=3)
    assert stats.completed_ticks == 1
    assert stats.failed_ticks == 2
    assert [failure.retry_delay_seconds for failure in failures] == [2.0, 4.0]
    assert [failure.error_code for failure in failures] == ["TimeoutError", "TimeoutError"]


def test_supervisor_resets_backoff_after_success():
    failures = []
    outcomes = iter([TimeoutError(), None, TimeoutError()])

    def tick():
        result = next(outcomes)
        if isinstance(result, Exception):
            raise result

    supervisor = ScheduledDiscoverySupervisor(
        tick, interval_seconds=3, maximum_error_backoff_seconds=10,
        on_failure=failures.append,
    )
    stats = supervisor.run(StopAfterWaits(3), maximum_cycles=3)
    assert stats.failed_ticks == 2
    assert stats.completed_ticks == 1
    assert [failure.retry_delay_seconds for failure in failures] == [3.0, 3.0]


def test_supervisor_validates_configuration():
    try:
        ScheduledDiscoverySupervisor(lambda: None, interval_seconds=0)
    except ValueError:
        pass
    else:
        raise AssertionError("zero interval must be rejected")
