"""Fail-closed boundary for provider response evidence capture."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .ingest_evidence import (
    ChronologyDecision,
    ParsedProviderTimestamp,
    QuarantineReason,
    RawResponseEvidence,
    capture_raw_response,
    parse_provider_timestamp,
    validate_event_chronology,
)
from .provider_contract import ProviderContract, ProviderLifecycle


@dataclass(frozen=True, slots=True)
class ProviderResponseInspection:
    evidence: RawResponseEvidence
    chronology: ChronologyDecision


def inspect_provider_response(
    *,
    contract: ProviderContract,
    adapter: Any,
    request_correlation_id: str,
    retrieved_at_utc: datetime,
    raw_body: bytes,
    published_timestamp: str | int | None = None,
    require_publication: bool = False,
    response_headers: dict[str, str] | None = None,
) -> ProviderResponseInspection:
    """Capture exact response bytes and validate publication chronology.

    The adapter identity must match the reviewed contract. Only an explicitly
    approved provider can cross this boundary. A malformed publication value
    is quarantined while the raw response evidence remains preserved.
    """
    if contract.lifecycle is not ProviderLifecycle.APPROVED:
        raise PermissionError("provider contract is not approved")
    adapter_source_id = getattr(adapter, "source_id", None)
    if adapter_source_id != contract.provider_id:
        raise PermissionError("adapter source identity does not match provider contract")

    evidence = capture_raw_response(
        source_id=contract.provider_id,
        request_correlation_id=request_correlation_id,
        retrieved_at_utc=retrieved_at_utc,
        raw_body=raw_body,
        response_headers=response_headers,
    )

    parsed_publication: ParsedProviderTimestamp | None = None
    if published_timestamp is not None:
        try:
            parsed_publication = parse_provider_timestamp(
                published_timestamp, contract.timestamp_semantics
            )
        except (TypeError, ValueError, OverflowError):
            return ProviderResponseInspection(
                evidence,
                ChronologyDecision(False, QuarantineReason.INVALID_PROVIDER_TIMESTAMP),
            )

    chronology = validate_event_chronology(
        retrieved_at_utc=evidence.retrieved_at_utc,
        published_at=parsed_publication,
        require_publication=require_publication,
    )
    return ProviderResponseInspection(evidence, chronology)
