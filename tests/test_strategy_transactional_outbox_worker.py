from datetime import datetime, timezone

from omegaplus_engine.strategy.transactional_outbox import TransactionalOutbox
from omegaplus_engine.strategy.transactional_outbox_dispatcher import OutboxDispatcher
from omegaplus_engine.strategy.transactional_outbox_worker import OutboxWorker


NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
NOW_TEXT = "2026-12-17T12:00:00Z"


def build_dispatcher(outbox, handler=lambda _event: None):
    return OutboxDispatcher(
        outbox=outbox, worker_id="supervised-worker", handler=handler,
        clock=lambda: NOW, lease_seconds=60, batch_size=5,
    )


def enqueue(outbox, event_id):
    outbox.enqueue(
        account_id="acct-a", event_id=event_id, event_type="test.event",
        payload={"id": event_id}, created_at_utc=NOW_TEXT,
    )


def test_worker_stops_cooperatively_after_stop_signal():
    outbox = TransactionalOutbox()
    waits = []
    state = {"stop": False}

    def wait(seconds):
        waits.append(seconds)
        state["stop"] = True

    worker = OutboxWorker(
        dispatcher=build_dispatcher(outbox),
        stop_requested=lambda: state["stop"],
        wait=wait,
        poll_interval_seconds=2.5,
    )
    result = worker.run()
    assert result == {
        "worker_id": "supervised-worker", "cycles": 1, "claimed": 0,
        "delivered": 0, "failed": 0, "worker_errors": 0,
        "callback_errors": 0, "stop_reason": "stop_requested",
    }
    assert waits == [2.5]
    outbox.close()


def test_worker_dispatches_multiple_batches_and_respects_cycle_bound():
    outbox = TransactionalOutbox()
    enqueue(outbox, "event-a")
    enqueue(outbox, "event-b")
    cycles = []
    waits = []
    worker = OutboxWorker(
        dispatcher=build_dispatcher(outbox),
        stop_requested=lambda: False,
        wait=waits.append,
        on_cycle=cycles.append,
    )
    result = worker.run(max_cycles=2)
    assert result == {
        "worker_id": "supervised-worker", "cycles": 2, "claimed": 2,
        "delivered": 2, "failed": 0, "worker_errors": 0,
        "callback_errors": 0, "stop_reason": "max_cycles",
    }
    assert len(cycles) == 2
    assert waits == [1.0]
    assert outbox.get_event(account_id="acct-a", event_id="event-a")["status"] == "delivered"
    assert outbox.get_event(account_id="acct-a", event_id="event-b")["status"] == "delivered"
    outbox.close()


def test_worker_isolates_dispatch_cycle_errors_and_continues():
    outbox = TransactionalOutbox()
    dispatcher = build_dispatcher(outbox)
    calls = {"count": 0}
    errors = []
    waits = []

    def broken_dispatch():
        calls["count"] += 1
        if calls["count"] == 1:
            raise OSError("temporary database interruption")
        return {"worker_id": dispatcher.worker_id, "claimed": 0, "outcomes": []}

    dispatcher.dispatch_once = broken_dispatch
    worker = OutboxWorker(
        dispatcher=dispatcher,
        stop_requested=lambda: False,
        wait=lambda seconds: waits.append(seconds),
        on_error=errors.append,
    )
    result = worker.run(max_cycles=2)
    assert result["worker_errors"] == 1
    assert result["callback_errors"] == 0
    assert result["cycles"] == 2
    assert len(errors) == 1
    assert isinstance(errors[0], OSError)
    assert waits == [1.0, 1.0]
    outbox.close()


def test_worker_isolates_telemetry_callback_failures_from_delivery():
    outbox = TransactionalOutbox()
    enqueue(outbox, "event-telemetry")
    reported = []

    def failing_cycle_sink(_result):
        raise RuntimeError("metrics backend unavailable")

    worker = OutboxWorker(
        dispatcher=build_dispatcher(outbox),
        stop_requested=lambda: False,
        wait=lambda _seconds: None,
        on_cycle=failing_cycle_sink,
    )
    result = worker.run(max_cycles=1)
    assert result["delivered"] == 1
    assert result["callback_errors"] == 1
    assert result["worker_errors"] == 0
    assert outbox.get_event(account_id="acct-a", event_id="event-telemetry")["status"] == "delivered"
    outbox.close()


def test_worker_counts_error_sink_failures_without_losing_cycle_isolation():
    outbox = TransactionalOutbox()
    dispatcher = build_dispatcher(outbox)
    calls = {"count": 0}

    def broken_dispatch():
        calls["count"] += 1
        raise OSError("temporary database interruption")

    def broken_error_sink(_error):
        raise RuntimeError("alert backend unavailable")

    dispatcher.dispatch_once = broken_dispatch
    worker = OutboxWorker(
        dispatcher=dispatcher,
        stop_requested=lambda: False,
        wait=lambda _seconds: None,
        on_error=broken_error_sink,
    )
    result = worker.run(max_cycles=2)
    assert calls["count"] == 2
    assert result["worker_errors"] == 2
    assert result["callback_errors"] == 2
    outbox.close()


def test_worker_rejects_invalid_configuration():
    outbox = TransactionalOutbox()
    dispatcher = build_dispatcher(outbox)
    import pytest

    with pytest.raises(ValueError, match="poll_interval_seconds"):
        OutboxWorker(
            dispatcher=dispatcher, stop_requested=lambda: False,
            wait=lambda _seconds: None, poll_interval_seconds=0,
        )
    with pytest.raises(ValueError, match="max_cycles"):
        OutboxWorker(
            dispatcher=dispatcher, stop_requested=lambda: False,
            wait=lambda _seconds: None,
        ).run(max_cycles=0)
    outbox.close()
