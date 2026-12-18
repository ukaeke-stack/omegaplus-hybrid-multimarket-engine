"""Crash-recoverable reconciliation of captured provider observations.

The processor callback must persist the canonical market contract and any
idempotent downstream enqueue before returning its contract ID. The ledger
acknowledgement is deliberately a later transaction: a crash between those
steps causes safe replay, not lost evidence. The callback must therefore use
stable contract IDs and idempotent registry writes.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from omegaplus_engine.data.observation_ledger import ObservationLedger


@dataclass(frozen=True, slots=True)
class ObservationRecoveryResult:
    claimed: int
    processed: tuple[int, ...]
    failed: tuple[tuple[int, str], ...]
    lease_lost: tuple[int, ...]


def process_pending_observations(
    ledger: ObservationLedger,
    processor: Callable[[dict[str, Any]], str],
    *,
    worker_id: str,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    lease_seconds: int = 120,
    limit: int = 100,
) -> ObservationRecoveryResult:
    """Lease pending evidence, persist its contract, then acknowledge the lease.

    A processor exception leaves the observation pending. Its lease expires and
    another worker can reclaim it. The processor must be idempotent because a
    process can crash after registry persistence but before ledger acknowledgement.
    """
    if not callable(processor):
        raise ValueError("processor must be callable")
    claimed_at = clock()
    if claimed_at.tzinfo is None or claimed_at.utcoffset() is None:
        raise ValueError("recovery clock must return timezone-aware timestamps")
    rows = ledger.claim_pending_processing(
        worker_id=worker_id,
        now_utc=claimed_at,
        lease_seconds=lease_seconds,
        limit=limit,
    )
    processed: list[int] = []
    failed: list[tuple[int, str]] = []
    lease_lost: list[int] = []
    for row in rows:
        observation_id = int(row["observation_id"])
        try:
            contract_id = processor(row)
            if not isinstance(contract_id, str) or not contract_id.strip():
                raise ValueError("processor must return a non-empty durable contract ID")
            completed_at = clock()
            if completed_at.tzinfo is None or completed_at.utcoffset() is None:
                raise ValueError("recovery clock must return timezone-aware timestamps")
            completed = ledger.complete_processing_claim(
                observation_id,
                contract_id,
                lease_token=row["lease_token"],
                processed_at_utc=completed_at,
            )
            if completed:
                processed.append(observation_id)
            else:
                lease_lost.append(observation_id)
        except Exception as exc:
            # Persist only a stable exception class, never provider payloads or secrets.
            failed.append((observation_id, type(exc).__name__))
    return ObservationRecoveryResult(
        claimed=len(rows),
        processed=tuple(processed),
        failed=tuple(failed),
        lease_lost=tuple(lease_lost),
    )
