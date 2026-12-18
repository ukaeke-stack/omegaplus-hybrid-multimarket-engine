"""Bounded end-to-end recovery for captured observations and training handoffs."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone

from omegaplus_engine.data.observation_ledger import (
    ObservationLedger,
    ObservationProcessingResult,
    process_pending_observations,
)
from .registry import MarketDiscoveryRegistry
from .training_handoff import SQLiteTrainingInbox
from .training_reconciliation import (
    TrainingHandoffReconciliation,
    reconcile_training_handoffs,
)


@dataclass(frozen=True, slots=True)
class RecoveryCycleResult:
    observations: ObservationProcessingResult
    training_handoffs: TrainingHandoffReconciliation


def run_recovery_cycle(
    ledger: ObservationLedger,
    registry: MarketDiscoveryRegistry,
    inbox: SQLiteTrainingInbox,
    observation_processor: Callable[[Mapping], str],
    *,
    worker_id: str,
    now_utc: datetime,
    observation_limit: int = 100,
    handoff_limit: int = 100,
    lease_seconds: int = 120,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> RecoveryCycleResult:
    """Recover both sides of the observation-to-training durable pipeline.

    Each stage commits to its own SQLite database. The ordering is intentional:
    process captured evidence into the discovery registry first, then accept
    eligible queue snapshots into the training inbox, and only then acknowledge
    producer queue entries. Repeated calls repair crashes at any boundary.
    """
    if not isinstance(ledger, ObservationLedger):
        raise TypeError("ledger must be an ObservationLedger")
    if not isinstance(registry, MarketDiscoveryRegistry):
        raise TypeError("registry must be a MarketDiscoveryRegistry")
    if not isinstance(inbox, SQLiteTrainingInbox):
        raise TypeError("inbox must be a SQLiteTrainingInbox")
    if not callable(observation_processor):
        raise TypeError("observation_processor must be callable")
    if not isinstance(worker_id, str) or not worker_id.strip():
        raise ValueError("worker_id cannot be empty")
    if now_utc.tzinfo is None or now_utc.utcoffset() is None:
        raise ValueError("now_utc must be timezone-aware")
    for name, value in (
        ("observation_limit", observation_limit),
        ("handoff_limit", handoff_limit),
        ("lease_seconds", lease_seconds),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be a positive integer")
    if not callable(clock):
        raise ValueError("clock must be callable")

    observations = process_pending_observations(
        ledger,
        observation_processor,
        worker_id=worker_id,
        now_utc=now_utc,
        lease_seconds=lease_seconds,
        limit=observation_limit,
        clock=clock,
    )
    handoffs = reconcile_training_handoffs(
        registry, inbox, limit=handoff_limit
    )
    return RecoveryCycleResult(
        observations=observations,
        training_handoffs=handoffs,
    )
