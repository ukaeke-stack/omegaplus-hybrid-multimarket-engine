"""Verified multi-source result ingestion into the operational prediction ledger.

This service is deliberately provider-neutral: callers supply MatchRecord values
from separately reviewed adapters. It reconciles trusted independent sources
before any immutable settlement event is appended.
"""
from __future__ import annotations

from datetime import datetime
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import (
    ResultSourceTrustPolicy,
    reconcile_result_sources,
)
from omegaplus_engine.reporting.performance_ledger import PredictionPerformanceLedger


class VerifiedResultSettlementService:
    """Reconcile and append a settlement for one published selection."""

    def __init__(
        self,
        ledger: PredictionPerformanceLedger,
        trust_policy: ResultSourceTrustPolicy,
    ) -> None:
        if not isinstance(ledger, PredictionPerformanceLedger):
            raise TypeError("ledger must be a PredictionPerformanceLedger")
        if not isinstance(trust_policy, ResultSourceTrustPolicy):
            raise TypeError("trust_policy must be a ResultSourceTrustPolicy")
        self._ledger = ledger
        self._trust_policy = trust_policy

    def settle_selection(
        self,
        selection_id: str,
        records: Iterable[MatchRecord],
        *,
        settled_at_utc: datetime,
    ) -> dict:
        """Settle only after independent trusted sources agree on fixture and score.

        The ledger enforces exact fixture identity against the immutable
        published selection and derives the Over 2.5 outcome from the final
        score. Repeated identical evidence is idempotent; changed evidence
        requires the ledger's explicit correction workflow.
        """
        consensus = reconcile_result_sources(records, self._trust_policy)
        return self._ledger.settle_over25_verified_consensus(
            selection_id,
            consensus=consensus,
            settled_at_utc=settled_at_utc,
        )
