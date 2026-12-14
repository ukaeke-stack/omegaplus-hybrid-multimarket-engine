"""Fail-closed bridge from verified settlement batches to shadow health evidence.

The pipeline emits evidence only when the entire supplied batch is clean and
the requested UTC kickoff window has enough verified paired observations.
It does not fetch providers, schedule ingestion, mutate forecasts, or trigger
promotion, rollback, or deployment.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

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

    Any quarantined fixture or result without a registered forecast blocks
    evidence generation for this run. Insufficient verified observations also
    blocks. The underlying append-only ledger retains valid settlements, so a
    later clean batch can retry without duplicating them.
    """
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
        window_start_utc=window_start_utc,
        window_end_utc=window_end_utc,
    )
    if settled_count < minimum_samples:
        return ShadowIngestionEvaluation(
            batch, None, ("insufficient_verified_settled_window_samples",)
        )

    effective_block_size = min(block_size, settled_count)
    evidence = ledger.build_health_window(
        market_id,
        candidate_id,
        benchmark_id=benchmark_id,
        window_start_utc=window_start_utc,
        window_end_utc=window_end_utc,
        minimum_samples=minimum_samples,
        bootstrap_replicates=bootstrap_replicates,
        block_size=effective_block_size,
        confidence_level=confidence_level,
        require_verified_sources=True,
    )
    return ShadowIngestionEvaluation(batch, evidence, ())
