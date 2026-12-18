"""Approved-contract ingestion boundary for raw evidence and chronology checks.

No transport, credentials, provider activation, or persistence is performed here.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Mapping

from omegaplus_engine.data.ingest_evidence import (
    ChronologyDecision,
    ParsedProviderTimestamp,
    QuarantineReason,
    RawResponseEvidence,
    capture_raw_response,
    parse_provider_timestamp,
    validate_event_chronology,
)
from omegaplus_engine.data.provider_contract import ProviderContract


@dataclass(frozen=True, slots=True)
class IngestionBoundaryResult:
    evidence: RawResponseEvidence
    chronology: ChronologyDecision
    published_at: ParsedProviderTimestamp | None
    kickoff_at: ParsedProviderTimestamp | None


def inspect_provider_response(
    *,
    contract: ProviderContract,
    adapter: object,
    request_correlation_id: str,
    retrieved_at_utc: datetime,
    raw_body: bytes,
    response_headers: Mapping[str, str] | None = None,
    published_timestamp: object | None = None,
    kickoff_timestamp: object | None = None,
    final_observed_at_utc: datetime | None = None,
    require_publication: bool = False,
) -> IngestionBoundaryResult:
    """Capture first, then validate timestamps under the approved contract.

    Contract/adapter mismatch raises and does not produce an accepted result.
    Timestamp errors return a deterministic quarantine decision with captured
    raw evidence retained for investigation.
    """
    contract.require_adapter_eligibility(adapter)
    evidence = capture_raw_response(
        source_id=contract.provider_id,
        request_correlation_id=request_correlation_id,
        retrieved_at_utc=retrieved_at_utc,
        raw_body=raw_body,
        response_headers=response_headers,
    )
    try:
        published = (
            parse_provider_timestamp(published_timestamp, contract.timestamp_semantics)
            if published_timestamp is not None else None
        )
        kickoff = (
            parse_provider_timestamp(kickoff_timestamp, contract.timestamp_semantics)
            if kickoff_timestamp is not None else None
        )
    except (TypeError, ValueError, OverflowError):
        return IngestionBoundaryResult(
            evidence=evidence,
            chronology=ChronologyDecision(False, QuarantineReason.INVALID_PROVIDER_TIMESTAMP),
            published_at=None,
            kickoff_at=None,
        )

    chronology = validate_event_chronology(
        retrieved_at_utc=retrieved_at_utc,
        published_at=published,
        kickoff_at=kickoff,
        final_observed_at_utc=final_observed_at_utc,
        require_publication=require_publication,
    )
    return IngestionBoundaryResult(evidence, chronology, published, kickoff)
