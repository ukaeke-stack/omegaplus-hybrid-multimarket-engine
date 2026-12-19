"""Supervised, operator-started lifecycle for Over 2.5 shadow work.

The worker accepts already prepared work items. It does not poll providers,
discover fixtures, schedule itself, promote models, deploy models, or wager.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import time
from typing import Any, Callable, Sequence

from omegaplus_engine.validation.schedule_leases import LeaseLostError, ShadowScheduleLeaseStore
from omegaplus_engine.validation.shadow_operations import (
    classify_provider_error,
    retry_delay_seconds,
)


@dataclass(frozen=True, slots=True)
class ShadowWorkItem:
    slot_key: str
    run_id: str
    input_fingerprint: str
    execute: Callable[[Callable[[], object]], Any]


def _utc_now(clock: Callable[[], datetime]) -> datetime:
    value = clock()
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("worker clock must return a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def run_supervised_shadow_cycle(
    lease_store: ShadowScheduleLeaseStore,
    *,
    scheduler_id: str,
    owner_id: str,
    work_items: Sequence[ShadowWorkItem],
    clock: Callable[[], datetime],
    lease_ttl: timedelta = timedelta(seconds=60),
    max_attempts: int = 3,
    stop_requested: Callable[[], bool] = lambda: False,
    sleep: Callable[[float], object] = time.sleep,
) -> dict[str, Any]:
    """Run one bounded cycle under a fenced lease; caller owns process supervision.

    Work-item callbacks must pass the supplied guard into every executor that
    supports it. A crash after a run-slot commit is recovered by replaying the
    same deterministic slot; downstream execution must be idempotent.
    """
    if not isinstance(lease_ttl, timedelta) or lease_ttl <= timedelta(0):
        raise ValueError("lease_ttl must be positive")
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
        raise ValueError("max_attempts must be a positive integer")
    if not scheduler_id.strip() or not owner_id.strip():
        raise ValueError("scheduler_id and owner_id are required")

    acquired_at = _utc_now(clock)
    lease = lease_store.acquire(
        scheduler_id, owner_id, now_utc=acquired_at, lease_ttl=lease_ttl,
    )
    if lease is None:
        return {"status": "lease_unavailable", "processed": [], "fencing_token": None}

    token = int(lease["fencing_token"])
    processed: list[dict[str, Any]] = []
    stopped = False
    released = False

    def guard() -> dict[str, Any]:
        # Renewing on every boundary both validates ownership and extends the
        # lease. A stale token can never renew after a takeover.
        return lease_store.renew(
            scheduler_id, owner_id, token,
            now_utc=_utc_now(clock), lease_ttl=lease_ttl,
        )

    try:
        for item in work_items:
            if stop_requested():
                stopped = True
                break
            outcome: dict[str, Any] = {
                "slot_key": item.slot_key, "run_id": item.run_id,
                "status": "failed", "attempts": 0,
            }
            try:
                guard()
                lease_store.record_run_slot(
                    scheduler_id, owner_id, token,
                    slot_key=item.slot_key, run_id=item.run_id,
                    input_fingerprint=item.input_fingerprint,
                    now_utc=_utc_now(clock),
                )
            except LeaseLostError as exc:
                outcome.update(status="lease_lost", error_code="lease_lost", error=str(exc))
                processed.append(outcome)
                stopped = True
                break
            for attempt in range(1, max_attempts + 1):
                if stop_requested():
                    stopped = True
                    outcome["status"] = "stopped"
                    break
                try:
                    guard()
                    result = item.execute(guard)
                    outcome.update(status="success", attempts=attempt, result=result)
                    break
                except LeaseLostError as exc:
                    outcome.update(
                        status="lease_lost", attempts=attempt,
                        error_code="lease_lost", error=str(exc),
                    )
                    stopped = True
                    break
                except Exception as exc:
                    code, retryable = classify_provider_error(exc)
                    outcome.update(
                        status="blocked" if not retryable else "retry_exhausted",
                        attempts=attempt, error_code=code, error=str(exc),
                    )
                    if not retryable or attempt >= max_attempts:
                        break
                    guard()
                    sleep(retry_delay_seconds(attempt))
            processed.append(outcome)
            if stopped:
                break
    finally:
        try:
            lease_store.release(
                scheduler_id, owner_id, token, now_utc=_utc_now(clock),
            )
            released = True
        except PermissionError:
            # Lease expiry/takeover means this worker no longer owns release.
            released = False

    status = "stopped" if stopped else "completed"
    if any(item["status"] in {"blocked", "retry_exhausted"} for item in processed):
        status = "completed_with_errors"
    return {
        "status": status, "processed": processed,
        "fencing_token": token, "lease_released": released,
    }
