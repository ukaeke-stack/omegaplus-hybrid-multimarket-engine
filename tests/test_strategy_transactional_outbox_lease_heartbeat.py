from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.transactional_outbox import TransactionalOutbox
from omegaplus_engine.strategy.transactional_outbox_dispatcher import OutboxDispatcher


NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)


def test_lease_aware_handler_can_renew_lease_during_long_work():
    outbox = TransactionalOutbox()
    outbox.enqueue(
        account_id="acct-a", event_id="long-task", event_type="task.run",
        payload={"task": "long"}, created_at_utc=NOW.isoformat().replace("+00:00", "Z"),
    )
    clock_values = iter([NOW + timedelta(seconds=10), NOW + timedelta(seconds=20),
                         NOW + timedelta(seconds=21)])
    heartbeat_results = []

    def handler(event, heartbeat):
        assert event.event_id == "long-task"
        heartbeat_results.append(heartbeat())
        heartbeat_results.append(heartbeat())

    dispatcher = OutboxDispatcher(
        outbox=outbox, worker_id="worker-heartbeat",
        lease_aware_handler=handler,
        clock=lambda: next(clock_values),
        lease_seconds=60,
    )
    result = dispatcher.dispatch_once(now=NOW)
    assert result["outcomes"] == [{"event_id": "long-task", "status": "delivered"}]
    assert len(heartbeat_results) == 2
    assert heartbeat_results[0]["status"] == "lease_extended"
    assert heartbeat_results[0]["lease_expires_at_utc"] == "2026-12-17T12:01:10Z"
    assert heartbeat_results[1]["lease_expires_at_utc"] == "2026-12-17T12:01:20Z"
    actions = [row["action"] for row in outbox.list_audit(account_id="acct-a", event_id="long-task")]
    assert actions == ["enqueued", "claimed", "lease_extended", "lease_extended", "delivered"]
    assert outbox.get_event(account_id="acct-a", event_id="long-task")["status"] == "delivered"
    outbox.close()


def test_dispatcher_requires_exactly_one_handler_mode():
    outbox = TransactionalOutbox()
    with pytest.raises(ValueError, match="exactly one"):
        OutboxDispatcher(outbox=outbox, worker_id="worker", handler=lambda _event: None,
                         lease_aware_handler=lambda _event, _heartbeat: None)
    with pytest.raises(ValueError, match="exactly one"):
        OutboxDispatcher(outbox=outbox, worker_id="worker")
    outbox.close()
