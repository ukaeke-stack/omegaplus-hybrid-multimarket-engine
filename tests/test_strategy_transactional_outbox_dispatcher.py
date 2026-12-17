from datetime import datetime, timezone

import pytest

from omegaplus_engine.strategy.transactional_outbox import TransactionalOutbox
from omegaplus_engine.strategy.transactional_outbox_dispatcher import OutboxDispatcher


NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
NOW_TEXT = "2026-12-17T12:00:00Z"


def make_event(outbox, event_id, *, max_attempts=3):
    return outbox.enqueue(
        account_id="acct-a", event_id=event_id, event_type="forecast.published",
        payload={"forecast_id": event_id}, created_at_utc=NOW_TEXT,
        max_attempts=max_attempts,
    )


def test_dispatcher_delivers_and_acknowledges_successful_handler():
    outbox = TransactionalOutbox()
    make_event(outbox, "event-success")
    seen = []

    def handler(event):
        seen.append((event.account_id, event.event_id, event.payload["forecast_id"]))

    dispatcher = OutboxDispatcher(
        outbox=outbox, worker_id="worker-1", handler=handler,
        clock=lambda: NOW, lease_seconds=30, batch_size=5,
    )
    result = dispatcher.dispatch_once(now=NOW)
    assert result == {
        "worker_id": "worker-1",
        "claimed": 1,
        "outcomes": [{"event_id": "event-success", "status": "delivered"}],
    }
    assert seen == [("acct-a", "event-success", "event-success")]
    assert outbox.get_event(account_id="acct-a", event_id="event-success")["status"] == "delivered"
    outbox.close()


def test_dispatcher_persists_handler_failure_for_retry():
    outbox = TransactionalOutbox(base_retry_seconds=3)
    make_event(outbox, "event-failure", max_attempts=2)

    def handler(_event):
        raise TimeoutError("downstream unavailable")

    dispatcher = OutboxDispatcher(
        outbox=outbox, worker_id="worker-1", handler=handler,
        clock=lambda: NOW,
    )
    result = dispatcher.dispatch_once(now=NOW)
    assert result["outcomes"] == [{"event_id": "event-failure", "status": "retry_scheduled"}]
    event = outbox.get_event(account_id="acct-a", event_id="event-failure")
    assert event["status"] == "pending"
    assert event["last_error"] == "TimeoutError: downstream unavailable"
    assert event["available_at_utc"] == "2026-12-17T12:00:03Z"
    outbox.close()


def test_dispatcher_moves_final_handler_failure_to_dead_letter():
    outbox = TransactionalOutbox()
    make_event(outbox, "event-terminal", max_attempts=1)
    dispatcher = OutboxDispatcher(
        outbox=outbox, worker_id="worker-1",
        handler=lambda _event: (_ for _ in ()).throw(RuntimeError("permanent")),
        clock=lambda: NOW,
    )
    result = dispatcher.dispatch_once(now=NOW)
    assert result["outcomes"] == [{"event_id": "event-terminal", "status": "dead_lettered"}]
    assert len(outbox.list_dead_letters(account_id="acct-a")) == 1
    outbox.close()


def test_dispatcher_returns_empty_batch_without_invoking_handler():
    outbox = TransactionalOutbox()
    called = []
    dispatcher = OutboxDispatcher(
        outbox=outbox, worker_id="worker-1",
        handler=lambda event: called.append(event), clock=lambda: NOW,
    )
    assert dispatcher.dispatch_once(now=NOW) == {
        "worker_id": "worker-1", "claimed": 0, "outcomes": []
    }
    assert called == []
    outbox.close()


def test_dispatcher_rejects_invalid_configuration():
    outbox = TransactionalOutbox()
    with pytest.raises(ValueError, match="handler"):
        OutboxDispatcher(outbox=outbox, worker_id="worker", handler=None)
    with pytest.raises(ValueError, match="lease_seconds"):
        OutboxDispatcher(outbox=outbox, worker_id="worker", handler=lambda _event: None, lease_seconds=0)
    outbox.close()
