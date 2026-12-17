from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.tenant_jobs import TenantJobQueueRouter
from omegaplus_engine.data.tenant_scheduler import TenantScheduleRouter


def now():
    return datetime(2026, 12, 17, 8, 0, tzinfo=timezone.utc)


def test_recurring_schedule_materializes_and_dispatches_idempotently(tmp_path):
    schedules = TenantScheduleRouter(tmp_path / "schedules")
    queues = TenantJobQueueRouter(tmp_path / "queues")
    store = schedules.open_account("acct-a")
    queue = queues.open_account("acct-a")
    schedule = store.create("refresh_forecasts", {"market": "all"}, interval_seconds=60,
                            first_run_at_utc=now(), now=now())
    assert store.materialize_due(now=now() + timedelta(minutes=2, seconds=1)) == 3
    assert store.dispatch_outbox(queues, now=now()) == 3
    assert store.dispatch_outbox(queues, now=now()) == 0
    claimed = [queue.claim(worker_id="worker", now=now()) for _ in range(3)]
    assert all(item is not None for item in claimed)
    assert len({item.idempotency_key for item in claimed}) == 3
    assert store.get(schedule.schedule_id).next_run_at_utc == "2026-12-17T08:03:00.000000Z"
    schedules.close()
    queues.close()


def test_outbox_replay_after_enqueue_before_mark_is_safe(tmp_path):
    schedules = TenantScheduleRouter(tmp_path / "schedules")
    queues = TenantJobQueueRouter(tmp_path / "queues")
    store = schedules.open_account("acct")
    queue = queues.open_account("acct")
    store.create("poll_provider", {"provider": "p1"}, interval_seconds=60,
                 first_run_at_utc=now(), now=now())
    store.materialize_due(now=now())
    row = store._db.execute("SELECT * FROM schedule_outbox").fetchone()
    queue.enqueue(row["occurrence_key"], row["job_type"], {"provider": "p1"}, now=now())
    # Simulate a crash before outbox acknowledgement: retry uses the same idempotency key.
    assert store.dispatch_outbox(queues, now=now()) == 1
    assert store.dispatch_outbox(queues, now=now()) == 0
    assert queue._db.execute("SELECT COUNT(*) FROM tenant_jobs").fetchone()[0] == 1
    schedules.close()
    queues.close()


def test_schedule_and_queue_databases_are_account_isolated(tmp_path):
    schedules = TenantScheduleRouter(tmp_path / "schedules")
    queues = TenantJobQueueRouter(tmp_path / "queues")
    a = schedules.open_account("a")
    b = schedules.open_account("b")
    a.create("job", {"x": 1}, interval_seconds=60, first_run_at_utc=now(), now=now())
    assert a.path != b.path
    a.materialize_due(now=now())
    a.dispatch_outbox(queues, now=now())
    assert queues.open_account("a").claim(worker_id="w", now=now()) is not None
    assert queues.open_account("b").claim(worker_id="w", now=now()) is None
    schedules.close()
    queues.close()


def test_paused_schedule_does_not_materialize_and_can_resume(tmp_path):
    router = TenantScheduleRouter(tmp_path / "schedules")
    store = router.open_account("acct")
    schedule = store.create("job", {}, interval_seconds=60, first_run_at_utc=now(), now=now())
    store.set_enabled(schedule.schedule_id, False)
    assert store.materialize_due(now=now() + timedelta(hours=1)) == 0
    store.set_enabled(schedule.schedule_id, True)
    assert store.materialize_due(now=now()) == 1
    router.close()


def test_schedule_bounds_and_account_identity_fail_closed(tmp_path):
    router = TenantScheduleRouter(tmp_path / "schedules")
    store = router.open_account("acct")
    with pytest.raises(ValueError, match="interval_seconds"):
        store.create("job", {}, interval_seconds=1, first_run_at_utc=now(), now=now())
    with pytest.raises(ValueError, match="past"):
        store.create("job", {}, interval_seconds=60,
                     first_run_at_utc=now() - timedelta(seconds=1), now=now())
    store.close()
    with pytest.raises(PermissionError, match="another account"):
        from omegaplus_engine.data.tenant_scheduler import TenantScheduleStore
        TenantScheduleStore(store.path, "other-account")
    router.close()
