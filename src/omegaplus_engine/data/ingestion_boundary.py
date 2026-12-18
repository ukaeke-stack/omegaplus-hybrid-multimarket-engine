"""Fail-closed boundary for approved provider response capture."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .ingest_evidence import (
    ChronologyDecision, ParsedProviderTimestamp, RawResponseEvidence,
    capture_raw_response, parse_provider_timestamp, validate_event_chronology,
)
from .provider_contract import ProviderContract, ProviderLifecycle


@dataclass(frozen=True, slots=True)
class ProviderResponseInspection:
    evidence: RawResponseEvidence
    chronology: ChronologyDecision


def inspect_provider_response(*, contract: ProviderContract, adapter: object,
                              request_correlation_id: str, retrieved_at_utc: datetime,
                              raw_body: bytes, published_timestamp: str | int | None = None,
                              kickoff_timestamp: str | int | None = None,
                              final_observed_at_utc: datetime | None = None,
                              require_publication: bool = False,
                              response_headers: dict[str, str] | None = None) -> ProviderResponseInspection:
    if not isinstance(contract, ProviderContract):
        raise ValueError("contract must be a ProviderContract")
    if contract.lifecycle is not ProviderLifecycle.APPROVED:
        raise PermissionError("provider contract is not approved")
    adapter_id = getattr(adapter, "source_id", None)
    if adapter_id != contract.provider_id:
        raise PermissionError("adapter source does not match provider contract")
    evidence = capture_raw_response(
        source_id=contract.provider_id,
        request_correlation_id=request_correlation_id,
        retrieved_at_utc=retrieved_at_utc,
        raw_body=raw_body,
        response_headers=response_headers,
    )
    published = None
    kickoff = None
    try:
        if published_timestamp is not None:
            published = parse_provider_timestamp(published_timestamp, contract.timestamp_semantics)
        if kickoff_timestamp is not None:
            kickoff = parse_provider_timestamp(kickoff_timestamp, contract.timestamp_semantics)
        chronology = validate_event_chronology(
            retrieved_at_utc=retrieved_at_utc,
            published_at=published,
            kickoff_at=kickoff,
            final_observed_at_utc=final_observed_at_utc,
            require_publication=require_publication,
        )
    except (TypeError, ValueError, OverflowError):
        from .ingest_evidence import ChronologyDecision, QuarantineReason
        chronology = ChronologyDecision(False, QuarantineReason.INVALID_PROVIDER_TIMESTAMP)
    return ProviderResponseInspection(evidence=evidence, chronology=chronology)
