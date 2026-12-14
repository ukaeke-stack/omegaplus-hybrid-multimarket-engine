"""Fail-closed bridge from verified settlement batches to shadow health evidence.

The pipeline emits evidence only when the entire supplied batch is clean and
the requested UTC kickoff window has enough verified paired observations.
It does not fetch providers, schedule ingestion, mutate forecasts, or trigger
promotion, rollback, or deployment.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math

from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.strategy.settlement_ingestion import (
    SettlementBatchReport,
    ingest_verified_settlement_batch,
)
from omegaplus_engine.strategy.shadow import ShadowForecastLedger


@dataclass(frozen=True, slots=True)
class ShadowIngestionEvaluation:
    batch: SettlementBatchReport
    health_window: object | None
    blocked_reasons: tuple[str, ...]

    @property
    def status(self) -> str:
        return "evidence_ready" if self.health_window is not None else "blocked"


def _utc_window_bound(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _positive_integer(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def ingest_and_evaluate_shadow_window(
    ledger: ShadowForecastLedger,
    market_id: str,
    candidate_id: str,
    records,
    trust_policy: ResultSourceTrustPolicy,
    *,
    benchmark_id: str,
    window_start_utc: datetime,
    window_end_utc: datetime,
    minimum_samples: int = 100,
    bootstrap_replicates: int = 2000,
    block_size: int = 5,
    confidence_level: float = 0.95,
) -> ShadowIngestionEvaluation:
    """Ingest results, then build a window only from a complete clean batch.

    Validate the entire evaluation contract before ingestion so malformed
    windows or bootstrap settings cannot cause partial settlement side effects.
    Any quarantined fixture or result without a registered forecast blocks
    evidence generation for this run. Valid immutable settlements remain
    available for a later idempotent retry.
    """
    if not isinstance(ledger, ShadowForecastLedger):
        raise ValueError("ledger must be a ShadowForecastLedger")
    if not isinstance(trust_policy, ResultSourceTrustPolicy):
        raise ValueError("trust_policy must be a ResultSourceTrustPolicy")
    for name, value in (("market_id", market_id), ("candidate_id", candidate_id),
                        ("benchmark_id", benchmark_id)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be non-empty")

    window_start = _utc_window_bound(window_start_utc, "window_start_utc")
    window_end = _utc_window_bound(window_end_utc, "window_end_utc")
    if window_start >= window_end:
        raise ValueError("window_start_utc must be earlier than window_end_utc")

    minimum_samples = _positive_integer(minimum_samples, "minimum_samples")
    bootstrap_replicates = _positive_integer(bootstrap_replicates, "bootstrap_replicates")
    block_size = _positive_integer(block_size, "block_size")
    if (isinstance(confidence_level, bool)
            or not isinstance(confidence_level, (int, float))
            or not math.isfinite(confidence_level)
            or not 0 < confidence_level < 1):
        raise ValueError("confidence_level must be finite and strictly between 0 and 1")

    batch = ingest_verified_settlement_batch(
        ledger, market_id, candidate_id, records, trust_policy
    )
    reasons = []
    if batch.quarantined:
        reasons.append("batch_contains_quarantined_results")
    if batch.missing_forecasts:
        reasons.append("batch_contains_results_without_registered_forecasts")
    if reasons:
        return ShadowIngestionEvaluation(batch, None, tuple(reasons))

    settled_count = ledger.count_settled_forecasts(
        market_id, candidate_id,
        window_start_utc=window_start,
        window_end_utc=window_end,
    )
    if settled_count < minimum_samples:
        return ShadowIngestionEvaluation(
            batch, None, ("insufficient_verified_settled_window_samples",)
        )

    evidence = ledger.build_health_window(
        market_id,
        candidate_id,
        benchmark_id=benchmark_id,
        window_start_utc=window_start,
        window_end_utc=window_end,
        minimum_samples=minimum_samples,
        bootstrap_replicates=bootstrap_replicates,
        block_size=min(block_size, settled_count),
        confidence_level=float(confidence_level),
        require_verified_sources=True,
    )
    return ShadowIngestionEvaluation(batch, evidence, ())
