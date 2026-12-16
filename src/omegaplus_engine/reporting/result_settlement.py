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
    """Reconcile and append settlements for published Over 2.5 selections."""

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
        """Settle only after independent trusted sources agree on fixture and score."""
        consensus = reconcile_result_sources(records, self._trust_policy)
        return self._ledger.settle_over25_verified_consensus(
            selection_id,
            consensus=consensus,
            settled_at_utc=settled_at_utc,
        )

    def settle_batch(
        self,
        batches: Iterable[tuple[str, Iterable[MatchRecord]]],
        *,
        settled_at_utc: datetime,
    ) -> dict:
        """Attempt each published selection independently and retain item failures.

        The batch is not a transaction: successful append-only settlements are
        retained when another selection lacks sufficient or consistent evidence.
        Re-running the same batch is safe because ledger settlement is idempotent.
        """
        if not isinstance(settled_at_utc, datetime) or settled_at_utc.tzinfo is None or settled_at_utc.utcoffset() is None:
            raise ValueError("settled_at_utc must be timezone-aware")
        prepared = []
        seen = set()
        for index, item in enumerate(batches):
            if not isinstance(item, tuple) or len(item) != 2:
                raise ValueError(f"batches[{index}] must be a (selection_id, records) tuple")
            selection_id, records = item
            if not isinstance(selection_id, str) or not selection_id.strip():
                raise ValueError(f"batches[{index}] selection_id must be non-empty")
            selection_id = selection_id.strip()
            if selection_id in seen:
                raise ValueError(f"duplicate selection_id in settlement batch: {selection_id}")
            seen.add(selection_id)
            prepared.append((selection_id, tuple(records)))

        outcomes = []
        for selection_id, records in prepared:
            try:
                result = self.settle_selection(
                    selection_id, records, settled_at_utc=settled_at_utc
                )
                outcomes.append({
                    "selection_id": selection_id,
                    "status": result["status"],
                    "event_id": result.get("event_id"),
                })
            except (KeyError, TypeError, ValueError) as exc:
                outcomes.append({
                    "selection_id": selection_id,
                    "status": "rejected",
                    "reason": str(exc),
                })

        settled = sum(item["status"] in {"settlement_appended", "existing_settlement_reused"} for item in outcomes)
        rejected = len(outcomes) - settled
        return {
            "attempted": len(outcomes),
            "settled_or_reused": settled,
            "rejected": rejected,
            "outcomes": outcomes,
        }
