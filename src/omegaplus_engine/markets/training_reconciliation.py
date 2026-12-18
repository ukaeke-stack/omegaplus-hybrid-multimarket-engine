"""Crash-recoverable bridge from the discovery queue to the training inbox.

The registry and inbox are separate SQLite databases. This helper deliberately
uses an at-least-once handoff: accept the immutable contract snapshot first,
then acknowledge the producer queue. A crash between those commits is repaired
by replay; the inbox's contract-bound payload hash makes that replay harmless.
This is not a cross-database atomic transaction or exactly-once execution.
"""
from __future__ import annotations

from dataclasses import dataclass

from .registry import MarketDiscoveryRegistry
from .training_handoff import SQLiteTrainingInbox


@dataclass(frozen=True, slots=True)
class TrainingHandoffReconciliation:
    examined: int
    newly_accepted: int
    already_accepted: int
    producer_acknowledged: int
    failed: int
    contract_ids: tuple[str, ...]


def reconcile_training_handoffs(
    registry: MarketDiscoveryRegistry,
    inbox: SQLiteTrainingInbox,
    *,
    limit: int = 100,
) -> TrainingHandoffReconciliation:
    """Replay pending eligible contracts into the durable inbox safely.

    The operation is restart-safe across the two independent SQLite stores.
    Failed/conflicting contracts remain pending for investigation; only a
    sanitized exception class is recorded in the producer registry.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be a positive integer")
    markets = registry.pending_training_markets(limit=limit)
    newly = duplicates = acknowledged = failed = 0
    processed: list[str] = []
    for market in markets:
        contract_id = market.contract_id
        processed.append(contract_id)
        if not market.eligible:
            # A formerly eligible queue entry may have been superseded by a
            # rejected snapshot. Do not hand it to training.
            failed += 1
            registry.record_training_dispatch_failure(
                contract_id, "INELIGIBLE_MARKET_SNAPSHOT"
            )
            continue
        try:
            accepted = inbox.accept(market)
            if accepted:
                newly += 1
            else:
                duplicates += 1
            if registry.mark_training_dispatched(contract_id):
                acknowledged += 1
        except Exception as exc:
            failed += 1
            registry.record_training_dispatch_failure(
                contract_id, type(exc).__name__[:64].upper()
            )
    return TrainingHandoffReconciliation(
        examined=len(processed),
        newly_accepted=newly,
        already_accepted=duplicates,
        producer_acknowledged=acknowledged,
        failed=failed,
        contract_ids=tuple(processed),
    )
