from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.validation.schedule_leases import ShadowScheduleLeaseStore
from omegaplus_engine.validation.supervised_shadow_worker import (
    ShadowWorkItem, run_supervised_shadow_cycle,
)

UTC = timezone.utc
START = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
FINGERPRINT = "a" * 64


def test_worker_executes_under_lease_and_releases(tmp_path):
    store = ShadowScheduleLeaseStore(tmp_path / "leases.sqlite")
    calls = []

    def execute(guard):
        calls.append("execute")
        guard()
        return {"market": "over_2_5_goals"}

    result = run_supervised_shadow_cycle(
        store, scheduler_id="over25", owner_id="worker-a",
        work_items=[ShadowWorkItem("slot-1", "run-1", FINGERPRINT, execute)],
        clock=lambda: START, sleep=lambda _: None,
    )
    assert result["status"] == "completed"
    assert result["processed"][0]["status"] == "success"
    assert result["lease_released"] is True
    assert calls == ["execute"]


def test_worker_retries_only_transient_failures_with_bounded_attempts(tmp_path):
    store = ShadowScheduleLeaseStore(tmp_path / "leases.sqlite")
    calls, delays = [], []

    def execute(_guard):
        calls.append(1)
        if len(calls) < 3:
            raise TimeoutError("temporary timeout")
        return "ok"

    result = run_supervised_shadow_cycle(
        store, scheduler_id="over25", owner_id="worker-a",
        work_items=[ShadowWorkItem("slot-1", "run-1", FINGERPRINT, execute)],
        clock=lambda: START, max_attempts=3,
        sleep=lambda seconds: delays.append(seconds),
    )
    assert result["processed"][0]["status"] == "success"
    assert result["processed"][0]["attempts"] == 3
    assert delays == [2, 4]


def test_worker_does_not_retry_permission_failures(tmp_path):
    store = ShadowScheduleLeaseStore(tmp_path / "leases.sqlite")
    calls = []

    def execute(_guard):
        calls.append(1)
        raise PermissionError("source permission missing")

    result = run_supervised_shadow_cycle(
        store, scheduler_id="over25", owner_id="worker-a",
        work_items=[ShadowWorkItem("slot-1", "run-1", FINGERPRINT, execute)],
        clock=lambda: START, max_attempts=4, sleep=lambda _: None,
    )
    assert result["status"] == "completed_with_errors"
    assert result["processed"][0]["status"] == "blocked"
    assert len(calls) == 1


def test_worker_stops_cleanly_before_next_item(tmp_path):
    store = ShadowScheduleLeaseStore(tmp_path / "leases.sqlite")
    count = {"executions": 0}

    def stop():
        return count["executions"] >= 1

    def execute(_guard):
        count["executions"] += 1

    result = run_supervised_shadow_cycle(
        store, scheduler_id="over25", owner_id="worker-a",
        work_items=[
            ShadowWorkItem("slot-1", "run-1", FINGERPRINT, execute),
            ShadowWorkItem("slot-2", "run-2", FINGERPRINT, execute),
        ],
        clock=lambda: START, stop_requested=stop, sleep=lambda _: None,
    )
    assert result["status"] == "stopped"
    assert count["executions"] == 1
    assert result["lease_released"] is True


def test_worker_refuses_cycle_when_another_owner_holds_lease(tmp_path):
    store = ShadowScheduleLeaseStore(tmp_path / "leases.sqlite")
    store.acquire("over25", "other-worker", now_utc=START, lease_ttl=timedelta(minutes=1))
    result = run_supervised_shadow_cycle(
        store, scheduler_id="over25", owner_id="worker-a",
        work_items=[], clock=lambda: START,
    )
    assert result == {
        "status": "lease_unavailable", "processed": [], "fencing_token": None,
    }


def test_worker_stops_when_fencing_token_is_replaced(tmp_path):
    store = ShadowScheduleLeaseStore(tmp_path / "leases.sqlite")
    current = {"now": START}
    effects = []

    def execute(guard):
        current["now"] = START + timedelta(minutes=2)
        replacement = store.acquire(
            "over25", "worker-b", now_utc=current["now"],
            lease_ttl=timedelta(minutes=1),
        )
        assert replacement is not None
        guard()
        effects.append("must-not-run")

    result = run_supervised_shadow_cycle(
        store, scheduler_id="over25", owner_id="worker-a",
        work_items=[ShadowWorkItem("slot-1", "run-1", FINGERPRINT, execute)],
        clock=lambda: current["now"], lease_ttl=timedelta(minutes=1),
        sleep=lambda _: None,
    )
    assert result["status"] == "stopped"
    assert result["processed"][0]["status"] == "lease_lost"
    assert result["processed"][0]["error_code"] == "lease_lost"
    assert result["lease_released"] is False
    assert effects == []



def test_worker_stops_remaining_items_immediately_after_lease_loss(tmp_path):
    store = ShadowScheduleLeaseStore(tmp_path / "leases.sqlite")
    current = {"now": START}
    executed = []

    def first_item(guard):
        current["now"] = START + timedelta(minutes=2)
        store.acquire(
            "over25", "worker-b", now_utc=current["now"],
            lease_ttl=timedelta(minutes=1),
        )
        guard()

    def second_item(_guard):
        executed.append("second")

    result = run_supervised_shadow_cycle(
        store, scheduler_id="over25", owner_id="worker-a",
        work_items=[
            ShadowWorkItem("slot-1", "run-1", FINGERPRINT, first_item),
            ShadowWorkItem("slot-2", "run-2", FINGERPRINT, second_item),
        ],
        clock=lambda: current["now"], lease_ttl=timedelta(minutes=1),
        sleep=lambda _: None,
    )
    assert result["status"] == "stopped"
    assert result["processed"][0]["status"] == "lease_lost"
    assert executed == []
    assert result["lease_released"] is False
