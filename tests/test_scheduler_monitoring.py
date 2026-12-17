from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.data.scheduler_monitoring import (
    SchedulerAlertCycle, SchedulerAlertEvaluator, SchedulerAlertEventStore,
    SchedulerHealthProbe,
)
from omegaplus_engine.data.scheduler_observability import SchedulerHealthStore


NOW = datetime(2026, 12, 17, 8, 0, tzinfo=timezone.utc)


class CleanReport:
    accounts_seen = 3
    accounts_failed = 0
    jobs_dispatched = 7


class PartialReport:
    accounts_seen = 4
    accounts_failed = 2
    jobs_dispatched = 5


def test_probe_separates_liveness_from_readiness(tmp_path):
    store = SchedulerHealthStore(tmp_path / "health.db")
    probe = SchedulerHealthProbe(store)
    assert probe.liveness() == {"live": True}
    assert probe.readiness(now=NOW).ready is False
    store.record_cycle(CleanReport(), finished_at=NOW)
    result = probe.readiness(now=NOW + timedelta(seconds=1))
    assert result.live and result.ready and result.status == "healthy"
    assert result.checks[1] == ("scheduler_cycle_successful", True)
    store.close()


def test_stale_scheduler_is_not_live_failure_but_not_ready(tmp_path):
    store = SchedulerHealthStore(tmp_path / "health.db")
    store.record_cycle(CleanReport(), finished_at=NOW - timedelta(hours=1))
    result = SchedulerHealthProbe(store).readiness(now=NOW)
    assert result.live is True
    assert result.ready is False
    assert result.status == "stale"
    store.close()


def test_alert_evaluator_emits_threshold_findings_and_deduplicates_by_cooldown():
    evaluator = SchedulerAlertEvaluator(
        consecutive_failures=2, partial_failures=2, lock_contentions=3,
        cooldown=timedelta(minutes=30),
    )
    from omegaplus_engine.data.scheduler_observability import SchedulerHealthSnapshot
    snapshot = SchedulerHealthSnapshot(
        status="degraded", observed_at_utc=NOW.isoformat(), last_cycle_at_utc=NOW.isoformat(),
        last_success_at_utc=None, consecutive_failed_cycles=2, cycles_in_window=4,
        failed_cycles_in_window=0, partial_cycles_in_window=2,
        lock_contentions_in_window=3, accounts_processed_in_window=8,
        jobs_dispatched_in_window=4, account_failures_in_window=4,
    )
    first = evaluator.evaluate(snapshot, now=NOW)
    repeated = evaluator.evaluate(snapshot, now=NOW + timedelta(minutes=5))
    assert {item.rule for item in first} == {
        "scheduler_consecutive_failures", "scheduler_partial_failures", "scheduler_lock_contention"
    }
    assert [item.deduplication_key for item in first] == [item.deduplication_key for item in repeated]


def test_alert_cycle_persists_only_one_event_per_cooldown_window(tmp_path):
    health = SchedulerHealthStore(tmp_path / "health.db")
    events = SchedulerAlertEventStore(tmp_path / "alerts.db")
    evaluator = SchedulerAlertEvaluator()
    cycle = SchedulerAlertCycle(health, evaluator, events)
    assert len(cycle.run(now=NOW)) == 1  # no scheduler cycle observed
    assert len(cycle.run(now=NOW + timedelta(minutes=2))) == 1
    assert len(events.list_events()) == 1
    assert events.list_events()[0]["rule"] == "scheduler_never_observed"
    events.close()
    health.close()


def test_alert_event_store_is_append_only_and_validates_limit(tmp_path):
    path = tmp_path / "alerts.db"
    events = SchedulerAlertEventStore(path)
    from omegaplus_engine.data.scheduler_monitoring import SchedulerAlert
    import hashlib
    alert = SchedulerAlert("scheduler_stale", "critical", "Scheduler cycle telemetry is stale.",
                           NOW.isoformat(), hashlib.sha256(b"dedup").hexdigest())
    assert events.record(alert) is True
    assert events.record(alert) is False
    with pytest.raises(sqlite3.IntegrityError):
        events._db.execute("UPDATE scheduler_alert_events SET message='changed'")
    with pytest.raises(sqlite3.IntegrityError):
        events._db.execute("DELETE FROM scheduler_alert_events")
    with pytest.raises(ValueError):
        events.list_events(limit=0)
    events.close()


def test_alerts_do_not_include_tenant_or_exception_details(tmp_path):
    health = SchedulerHealthStore(tmp_path / "health.db")
    events = SchedulerAlertEventStore(tmp_path / "alerts.db")
    health.record_cycle(PartialReport(), finished_at=NOW)
    cycle = SchedulerAlertCycle(
        health, SchedulerAlertEvaluator(consecutive_failures=1), events
    )
    cycle.run(now=NOW + timedelta(seconds=1))
    text = repr(events.list_events())
    assert "account-private-id" not in text
    assert "bearer" not in text.lower()
    assert "exception message" not in text.lower()
    events.close()
    health.close()
