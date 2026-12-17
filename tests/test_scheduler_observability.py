from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.data.scheduler_observability import SchedulerHealthStore


NOW = datetime(2026, 12, 17, 8, 0, tzinfo=timezone.utc)


class Report:
    accounts_seen = 4
    accounts_failed = 1
    jobs_dispatched = 9


def test_health_snapshot_reports_partial_cycle_and_lock_contention(tmp_path):
    store = SchedulerHealthStore(tmp_path / "health.sqlite3")
    store.record_cycle(Report(), finished_at=NOW, duration_ms=125)
    store.record_lock_contention(occurred_at=NOW + timedelta(minutes=1))
    snapshot = store.health_snapshot(now=NOW + timedelta(minutes=2))
    assert snapshot.status == "degraded"
    assert snapshot.cycles_in_window == 1
    assert snapshot.partial_cycles_in_window == 1
    assert snapshot.lock_contentions_in_window == 1
    assert snapshot.accounts_processed_in_window == 4
    assert snapshot.jobs_dispatched_in_window == 9
    assert snapshot.account_failures_in_window == 1
    store.close()


def test_health_snapshot_tracks_fatal_failure_and_recovers(tmp_path):
    store = SchedulerHealthStore(tmp_path / "health.sqlite3")
    store.record_cycle_failure("directory_unavailable", occurred_at=NOW)
    assert store.health_snapshot(now=NOW + timedelta(seconds=1)).status == "degraded"
    class CleanReport:
        accounts_seen = 3
        accounts_failed = 0
        jobs_dispatched = 8

    store.record_cycle(CleanReport(), finished_at=NOW + timedelta(minutes=1))
    recovered = store.health_snapshot(now=NOW + timedelta(minutes=2))
    assert recovered.status == "healthy"
    assert recovered.failed_cycles_in_window == 1
    assert recovered.consecutive_failed_cycles == 0
    store.close()


def test_health_snapshot_distinguishes_unknown_and_stale(tmp_path):
    store = SchedulerHealthStore(tmp_path / "health.sqlite3")
    assert store.health_snapshot(now=NOW).status == "unknown"
    store.record_cycle(Report(), finished_at=NOW)
    assert store.health_snapshot(now=NOW + timedelta(minutes=16)).status == "stale"
    store.close()


def test_health_events_are_append_only(tmp_path):
    path = tmp_path / "health.sqlite3"
    store = SchedulerHealthStore(path)
    store.record_cycle_failure("unexpected", occurred_at=NOW)
    with pytest.raises(sqlite3.IntegrityError):
        store._db.execute("UPDATE scheduler_health_events SET error_code='changed'")
    with pytest.raises(sqlite3.IntegrityError):
        store._db.execute("DELETE FROM scheduler_health_events")
    store.close()


def test_invalid_health_metrics_and_time_windows_are_rejected(tmp_path):
    store = SchedulerHealthStore(tmp_path / "health.sqlite3")
    with pytest.raises(ValueError):
        store._append("cycle_completed", NOW, accounts_seen=1, accounts_failed=2)
    with pytest.raises(ValueError):
        store.health_snapshot(now=NOW, window=timedelta(0))
    store.close()


def test_health_snapshot_reports_stale_when_last_cycle_falls_outside_window(tmp_path):
    store = SchedulerHealthStore(tmp_path / "health.sqlite3")
    store.record_cycle(Report(), finished_at=NOW - timedelta(hours=2))
    snapshot = store.health_snapshot(
        now=NOW, window=timedelta(hours=1), stale_after=timedelta(minutes=15)
    )
    assert snapshot.status == "stale"
    assert snapshot.cycles_in_window == 0
    assert snapshot.last_cycle_at_utc is not None
    store.close()
