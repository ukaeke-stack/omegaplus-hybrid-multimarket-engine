"""Deterministic batch orchestration for verified prospective shadow settlements.

This module consumes already-fetched canonical provider records. It does not
perform network requests, authenticate providers, or schedule recurring jobs.
Invalid or conflicting fixture groups are quarantined independently; valid
groups can settle without allowing one bad fixture to abort the entire batch.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.strategy.shadow import ShadowForecastLedger


@dataclass(frozen=True, slots=True)
class QuarantinedSettlement:
    match_id: str
    reason: str


@dataclass(frozen=True, slots=True)
class SettlementBatchReport:
    processed_groups: int
    newly_settled: tuple[str, ...]
    already_settled: tuple[str, ...]
    quarantined: tuple[QuarantinedSettlement, ...]
    missing_forecasts: tuple[str, ...]

    @property
    def settled_count(self) -> int:
        return len(self.newly_settled) + len(self.already_settled)


def ingest_verified_settlement_batch(
    ledger: ShadowForecastLedger,
    market_id: str,
    candidate_id: str,
    records: Iterable[MatchRecord],
    policy: ResultSourceTrustPolicy,
) -> SettlementBatchReport:
    """Reconcile and settle each fixture group using the configured trust policy.

    Records are grouped by canonical match_id. Each group must independently
    satisfy the minimum-source policy and exact fixture/score agreement.
    Repeated identical batches are idempotent through the ledger's immutable
    settlement fingerprint. Conflicts are quarantined and never overwrite an
    existing settlement. A group without a registered prospective forecast is
    reported separately and is not written.
    """
    if not isinstance(ledger, ShadowForecastLedger):
        raise ValueError("ledger must be a ShadowForecastLedger")
    if not isinstance(market_id, str) or not market_id.strip():
        raise ValueError("market_id must be non-empty")
    if not isinstance(candidate_id, str) or not candidate_id.strip():
        raise ValueError("candidate_id must be non-empty")
    if not isinstance(policy, ResultSourceTrustPolicy):
        raise ValueError("policy must be a ResultSourceTrustPolicy")

    groups: dict[str, list[MatchRecord]] = defaultdict(list)
    quarantined: list[QuarantinedSettlement] = []
    for index, record in enumerate(records):
        if not isinstance(record, MatchRecord):
            quarantined.append(
                QuarantinedSettlement(f"<invalid-record-{index}>", "record is not a canonical MatchRecord")
            )
            continue
        if not isinstance(record.match_id, str) or not record.match_id.strip():
            quarantined.append(
                QuarantinedSettlement(f"<invalid-record-{index}>", "match_id must be non-empty")
            )
            continue
        groups[record.match_id.strip()].append(record)

    newly_settled: list[str] = []
    already_settled: list[str] = []
    missing_forecasts: list[str] = []

    for match_id in sorted(groups):
        try:
            result = ledger.settle_from_verified_result_sources(
                market_id.strip(), candidate_id.strip(), groups[match_id], policy
            )
        except KeyError as exc:
            if "no prospective shadow forecast" in str(exc):
                missing_forecasts.append(match_id)
            else:
                quarantined.append(QuarantinedSettlement(match_id, str(exc)))
        except ValueError as exc:
            quarantined.append(QuarantinedSettlement(match_id, str(exc)))
        else:
            if result["status"] == "settlement_recorded":
                newly_settled.append(match_id)
            elif result["status"] == "existing_settlement_reused":
                already_settled.append(match_id)
            else:
                quarantined.append(
                    QuarantinedSettlement(match_id, f"unexpected settlement status: {result['status']!r}")
                )

    return SettlementBatchReport(
        processed_groups=len(groups),
        newly_settled=tuple(newly_settled),
        already_settled=tuple(already_settled),
        quarantined=tuple(sorted(quarantined, key=lambda item: item.match_id)),
        missing_forecasts=tuple(missing_forecasts),
    )
