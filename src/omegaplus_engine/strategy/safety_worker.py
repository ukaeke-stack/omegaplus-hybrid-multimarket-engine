"""Single-cycle worker for durable safety-operation outbox requests.

The worker is intentionally pull-based: a supervisor must invoke process_one.
It never starts a background loop, schedules itself, or authorizes model serving.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

from .safety_operations import SafetyOperationOutbox


def _is_retryable_storage_error(error: BaseException) -> bool:
    if not isinstance(error, sqlite3.OperationalError):
        return False
    message = str(error).casefold()
    return "locked" in message or "busy" in message


class SafetyOperationWorker:
    """Process at most one durable safety request per explicit invocation."""

    def __init__(
        self, outbox: SafetyOperationOutbox, *, worker_id: str,
        lease_seconds: float = 30.0,
    ) -> None:
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        self.outbox = outbox
        self.worker_id = worker_id.strip()
        self.lease_seconds = lease_seconds

    def heartbeat(
        self, *, now: datetime, status: str = "active", detail: dict | None = None,
    ) -> dict:
        """Persist one explicit heartbeat for an external supervisor to schedule."""
        return self.outbox.record_worker_heartbeat(
            self.worker_id, status=status, now=now, detail=detail,
        )

    def process_one(self, *, now: datetime) -> dict:
        """Claim and apply one request; return an inspectable outcome.

        Unknown/programming failures are terminal. Only SQLite lock/busy
        contention is retried. A lease lost during recovery is never reused.
        """
        operation = self.outbox.claim(
            self.worker_id, now=now, lease_seconds=self.lease_seconds,
        )
        if operation is None:
            return {"status": "idle", "worker_id": self.worker_id}
        operation_id = operation["operation_id"]
        try:
            event = self.outbox.complete(
                operation_id, operation["lease_token"], committed_at=now,
            )
        except Exception as error:
            # Completion can fail after the transaction committed but before
            # the caller received confirmation. Inspect durable state first.
            current = self.outbox.get(operation_id)
            if current["status"] == "committed":
                return {
                    "status": "committed", "operation_id": operation_id,
                    "event": self.outbox.get(operation_id),
                    "confirmation_recovered": True,
                }
            failed = self.outbox.fail(
                operation_id, operation["lease_token"],
                error=f"{type(error).__name__}: {error}",
                retryable=_is_retryable_storage_error(error), now=now,
            )
            return {
                "status": failed["status"], "operation_id": operation_id,
                "attempts": failed["attempts"], "error": failed["last_error"],
            }
        return {
            "status": "committed", "operation_id": operation_id,
            "event": event, "confirmation_recovered": False,
        }
