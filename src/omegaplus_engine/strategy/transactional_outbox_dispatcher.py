"""Synchronous one-batch dispatcher for the transactional outbox.

Handlers must be idempotent by (account_id, event_id). Delivery is at-least-once:
a process can complete a side effect and stop before the acknowledgement commits.
Lease-aware handlers may call the supplied heartbeat callback during long work.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from omegaplus_engine.strategy.transactional_outbox import OutboxEvent, TransactionalOutbox


class OutboxDispatcher:
    """Claim a bounded batch, invoke a handler, and persist each delivery result."""

    def __init__(
        self,
        *,
        outbox: TransactionalOutbox,
        worker_id: str,
        handler: Callable[[OutboxEvent], None] | None = None,
        lease_aware_handler: Callable[[OutboxEvent, Callable[[], dict[str, str]]], None] | None = None,
        clock: Callable[[], datetime] | None = None,
        lease_seconds: int = 60,
        batch_size: int = 10,
        account_id: str | None = None,
    ) -> None:
        if (handler is None) == (lease_aware_handler is None):
            raise ValueError("provide exactly one of handler or lease_aware_handler")
        if handler is not None and not callable(handler):
            raise ValueError("handler must be callable")
        if lease_aware_handler is not None and not callable(lease_aware_handler):
            raise ValueError("lease_aware_handler must be callable")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds <= 0:
            raise ValueError("lease_seconds must be a positive integer")
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or not 1 <= batch_size <= 500:
            raise ValueError("batch_size must be an integer between 1 and 500")
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        self.outbox = outbox
        self.worker_id = worker_id.strip()
        self.handler = handler
        self.lease_aware_handler = lease_aware_handler
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.lease_seconds = lease_seconds
        self.batch_size = batch_size
        self.account_id = account_id

    def dispatch_once(self, *, now: datetime | None = None) -> dict[str, object]:
        claimed_at = now or self.clock()
        events = self.outbox.claim(
            worker_id=self.worker_id,
            now=claimed_at,
            lease_seconds=self.lease_seconds,
            limit=self.batch_size,
            account_id=self.account_id,
        )
        outcomes: list[dict[str, str]] = []
        for event in events:
            try:
                def heartbeat() -> dict[str, str]:
                    renewed_at = self.clock()
                    return self.outbox.extend_lease(
                        account_id=event.account_id,
                        event_id=event.event_id,
                        lease_token=event.lease_token,
                        renewed_at_utc=renewed_at.isoformat().replace("+00:00", "Z"),
                        lease_seconds=self.lease_seconds,
                    )

                if self.lease_aware_handler is not None:
                    self.lease_aware_handler(event, heartbeat)
                else:
                    assert self.handler is not None
                    self.handler(event)
            except Exception as exc:
                failure_time = self.clock()
                result = self.outbox.fail(
                    account_id=event.account_id,
                    event_id=event.event_id,
                    lease_token=event.lease_token,
                    error=f"{type(exc).__name__}: {exc}",
                    failed_at_utc=failure_time.isoformat().replace("+00:00", "Z"),
                )
                outcomes.append({
                    "event_id": event.event_id,
                    "status": result["status"],
                })
            else:
                delivered_time = self.clock()
                self.outbox.acknowledge(
                    account_id=event.account_id,
                    event_id=event.event_id,
                    lease_token=event.lease_token,
                    delivered_at_utc=delivered_time.isoformat().replace("+00:00", "Z"),
                )
                outcomes.append({"event_id": event.event_id, "status": "delivered"})
        return {
            "worker_id": self.worker_id,
            "claimed": len(events),
            "outcomes": outcomes,
        }
