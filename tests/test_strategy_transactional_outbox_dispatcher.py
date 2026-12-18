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


def test_side_effect_then_ack_crash_is_deduplicated_on_retry(tmp_path, monkeypatch):
    from omegaplus_engine.strategy.idempotent_outbox_consumer import SQLiteIdempotentConsumer

    outbox = TransactionalOutbox(str(tmp_path / "outbox.sqlite"))
    consumer = SQLiteIdempotentConsumer(str(tmp_path / "consumer.sqlite"))
    make_event(outbox, "event-crash-window")
    consumer._db.execute(
        "CREATE TABLE applied_effects (account_id TEXT, event_id TEXT, value TEXT, "
        "PRIMARY KEY(account_id,event_id))"
    )
    consumer._db.commit()
    calls = []

    def apply_effect(connection, event):
        calls.append(event.event_id)
        connection.execute(
            "INSERT INTO applied_effects VALUES(?,?,?)",
            (event.account_id, event.event_id, event.payload["forecast_id"]),
        )

    def handler(event):
        consumer.process(event, apply_effect)

    original_ack = outbox.acknowledge
    ack_calls = {"count": 0}

    def crash_before_ack(**kwargs):
        ack_calls["count"] += 1
        if ack_calls["count"] == 1:
            raise RuntimeError("simulated worker crash before acknowledgement")
        return original_ack(**kwargs)

    monkeypatch.setattr(outbox, "acknowledge", crash_before_ack)
    first = OutboxDispatcher(
        outbox=outbox, worker_id="worker-a", handler=handler,
        clock=lambda: NOW, lease_seconds=5,
    )
    with pytest.raises(RuntimeError, match="simulated worker crash"):
        first.dispatch_once(now=NOW)
    assert outbox.get_event(account_id="acct-a", event_id="event-crash-window")["status"] == "inflight"
    assert calls == ["event-crash-window"]

    retry_time = datetime(2026, 12, 17, 12, 0, 6, tzinfo=timezone.utc)
    second = OutboxDispatcher(
        outbox=outbox, worker_id="worker-b", handler=handler,
        clock=lambda: retry_time, lease_seconds=30,
    )
    result = second.dispatch_once(now=retry_time)
    assert result["outcomes"] == [{"event_id": "event-crash-window", "status": "delivered"}]
    assert calls == ["event-crash-window"]
    applied = consumer._db.execute("SELECT COUNT(*) FROM applied_effects").fetchone()[0]
    assert applied == 1
    assert outbox.get_event(account_id="acct-a", event_id="event-crash-window")["status"] == "delivered"
    consumer.close()
    outbox.close()


def test_consumer_rolls_back_receipt_when_local_effect_fails(tmp_path):
    from omegaplus_engine.strategy.idempotent_outbox_consumer import SQLiteIdempotentConsumer
    from omegaplus_engine.strategy.transactional_outbox import OutboxEvent

    consumer = SQLiteIdempotentConsumer(str(tmp_path / "consumer.sqlite"))
    event = OutboxEvent("acct-a", "evt-1", "test", {"value": 1}, 1, "token", "2026-12-17T12:01:00Z")
    with pytest.raises(RuntimeError, match="local write failed"):
        consumer.process(event, lambda _db, _event: (_ for _ in ()).throw(RuntimeError("local write failed")))
    result = consumer.process(event, lambda _db, _event: None)
    assert result["status"] == "processed"
    consumer.close()


def test_consumer_rejects_conflicting_reuse_of_event_identity(tmp_path):
    from omegaplus_engine.strategy.idempotent_outbox_consumer import SQLiteIdempotentConsumer
    from omegaplus_engine.strategy.transactional_outbox import OutboxEvent

    consumer = SQLiteIdempotentConsumer(str(tmp_path / "consumer.sqlite"))
    first = OutboxEvent("acct-a", "evt-1", "test", {"value": 1}, 1, "token", "2026-12-17T12:01:00Z")
    conflicting = OutboxEvent("acct-a", "evt-1", "test", {"value": 2}, 1, "token-2", "2026-12-17T12:02:00Z")
    consumer.process(first, lambda _db, _event: None)
    with pytest.raises(ValueError, match="conflicting content"):
        consumer.process(conflicting, lambda _db, _event: None)
    consumer.close()
