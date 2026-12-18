"""Verified multi-source results to prospective shadow settlement bridge.

The bridge is the preferred settlement path: it reconciles independent,
operator-allowlisted result sources before allowing a shadow outcome to be
recorded. It does not authenticate the upstream transport or source ownership.
"""
from __future__ import annotations

from dataclasses import dataclass

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import (
    ResultSourceTrustPolicy,
    reconcile_result_sources,
)
from omegaplus_engine.strategy.shadow import ShadowForecastLedger


@dataclass(frozen=True, slots=True)
class VerifiedShadowSettlement:
    match_id: str
    source_ids: tuple[str, ...]
    policy_version: str
    consensus_fingerprint: str
    settlement_fingerprint: str
    status: str


def settle_shadow_from_verified_results(
    ledger: ShadowForecastLedger,
    market_id: str,
    candidate_id: str,
    records: tuple[MatchRecord, ...] | list[MatchRecord],
    policy: ResultSourceTrustPolicy,
) -> VerifiedShadowSettlement:
    """Reconcile independent sources, then settle only their canonical consensus."""
    if not isinstance(ledger, ShadowForecastLedger):
        raise TypeError("ledger must be a ShadowForecastLedger")
    if not isinstance(policy, ResultSourceTrustPolicy):
        raise TypeError("policy must be a ResultSourceTrustPolicy")
    consensus = reconcile_result_sources(records, policy)
    settled = ledger.settle_verified_match_record(
        market_id, candidate_id, consensus.match_record,
        source_ids=consensus.source_ids,
        policy_version=consensus.policy_version,
        consensus_fingerprint=consensus.consensus_fingerprint,
    )
    return VerifiedShadowSettlement(
        match_id=consensus.match_record.match_id,
        source_ids=consensus.source_ids,
        policy_version=consensus.policy_version,
        consensus_fingerprint=consensus.consensus_fingerprint,
        settlement_fingerprint=settled["settlement_fingerprint"],
        status=settled["status"],
    )
