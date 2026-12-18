"""Production startup gate: reconcile durable evidence before polling providers."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone

from omegaplus_engine.data.observation_ledger import ObservationLedger
from .recovery_cycle import RecoveryCycleResult, run_recovery_cycle
from .registry import MarketDiscoveryRegistry
from .training_handoff import SQLiteTrainingInbox


class StartupRecoveryError(RuntimeError):
    """Raised when durable recovery is incomplete or reports failed work."""


@dataclass(frozen=True, slots=True)
class ProductionServiceResult:
    recovery: RecoveryCycleResult
    supervisor: object


def run_production_service(
    runtime: object,
    *,
    ledger: ObservationLedger,
    registry: MarketDiscoveryRegistry,
    inbox: SQLiteTrainingInbox,
    observation_processor: Callable[[Mapping], str],
    stop_signal: object,
    worker_id: str,
    interval_seconds: float,
    maximum_error_backoff_seconds: float = 900.0,
    observation_limit: int = 100,
    handoff_limit: int = 100,
    lease_seconds: int = 120,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    maximum_cycles: int | None = None,
) -> ProductionServiceResult:
    """Recover durable work before the first scheduled provider-discovery tick.

    A recovery stage that reports failed or lease-lost observations, or failed
    training handoffs, blocks provider polling. Successful recovery is followed
    by the runtime's mandatory-gated supervisor. This is a single-host startup
    coordinator, not a distributed leader-election mechanism.
    """
    if not callable(clock):
        raise ValueError("clock must be callable")
    now = clock()
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("production service clock must return timezone-aware datetimes")
    create_supervisor = getattr(runtime, "create_supervisor", None)
    if not callable(create_supervisor):
        raise TypeError("runtime must expose create_supervisor")
    recovery = run_recovery_cycle(
        ledger,
        registry,
        inbox,
        observation_processor,
        worker_id=worker_id,
        now_utc=now,
        observation_limit=observation_limit,
        handoff_limit=handoff_limit,
        lease_seconds=lease_seconds,
        clock=clock,
    )
    failures = {
        "observation_failures": recovery.observations.failed,
        "observation_lease_losses": recovery.observations.lease_lost,
        "training_handoff_failures": recovery.training_handoffs.failed,
    }
    if any(value > 0 for value in failures.values()):
        # Do not expose provider payloads or exception messages in this error.
        raise StartupRecoveryError(
            "startup recovery blocked provider polling: "
            + ", ".join(f"{key}={value}" for key, value in failures.items())
        )
    supervisor = create_supervisor(
        interval_seconds=interval_seconds,
        maximum_error_backoff_seconds=maximum_error_backoff_seconds,
    )
    supervisor_result = supervisor.run(
        stop_signal,
        maximum_cycles=maximum_cycles,
    )
    return ProductionServiceResult(recovery=recovery, supervisor=supervisor_result)
