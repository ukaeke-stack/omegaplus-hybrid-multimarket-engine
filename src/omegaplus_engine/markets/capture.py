"""Authorized, byte-preserving provider response capture boundary.

Adapters may hand the exact response bytes and source-derived record identities
to this boundary. Local observation time is recorded separately from provider
publication metadata; this module never invents publication timestamps.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone

from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.data.provider_authorization import ProviderAuthorization
from .discovery import ProviderMarketOffer


@dataclass(frozen=True, slots=True)
class ProviderObservationRecord:
    """One provider record identified from a single exact HTTP response."""

    source_record_id: str
    competition: str
    result_state: str | None = None
    kickoff_at_utc: datetime | None = None

    def __post_init__(self) -> None:
        if not self.source_record_id.strip():
            raise ValueError("source_record_id cannot be empty")
        if not isinstance(self.competition, str) or not self.competition.strip():
            raise ValueError("competition must be a non-empty string")
        if self.kickoff_at_utc is not None and (
            self.kickoff_at_utc.tzinfo is None or self.kickoff_at_utc.utcoffset() is None
        ):
            raise ValueError("kickoff_at_utc must be timezone-aware")


@dataclass(frozen=True, slots=True)
class ProviderObservationBatch:
    """Exact response envelope plus source-derived record identities."""

    provider_id: str
    source_endpoint: str
    observed_at_utc: datetime
    raw_payload: bytes
    records: tuple[ProviderObservationRecord, ...]
    collector_version: str
    response_status: int
    response_headers: Mapping[str, str]
    provider_revision: str | None = None

    def __post_init__(self) -> None:
        if not self.provider_id.strip() or not self.collector_version.strip():
            raise ValueError("provider_id and collector_version are required")
        if self.observed_at_utc.tzinfo is None or self.observed_at_utc.utcoffset() is None:
            raise ValueError("observed_at_utc must be timezone-aware")
        if not isinstance(self.raw_payload, bytes) or not self.raw_payload:
            raise ValueError("raw_payload must contain the exact non-empty response bytes")
        if not self.records:
            raise ValueError("at least one source record identity is required")
        if len({record.source_record_id for record in self.records}) != len(self.records):
            raise ValueError("duplicate source record IDs in one response batch")
        if not 200 <= self.response_status <= 299:
            raise ValueError("only successful provider responses may enter the observation ledger")


def capture_provider_observation_batch(
    batch: ProviderObservationBatch,
    ledger: ObservationLedger,
    *,
    authorization: ProviderAuthorization,
    authorized_providers: frozenset[str],
    captured_at_utc: datetime,
) -> tuple[int, ...]:
    """Persist a successful response only under current, provider-scoped rights.

    The observed timestamp is the local capture instant supplied by the caller.
    It is never replaced with provider Date/Last-Modified or a result publication
    timestamp. Each record points to the same exact response bytes and digest.
    """
    if captured_at_utc.tzinfo is None or captured_at_utc.utcoffset() is None:
        raise ValueError("captured_at_utc must be timezone-aware")
    captured = captured_at_utc.astimezone(timezone.utc)
    observed = batch.observed_at_utc.astimezone(timezone.utc)
    if observed != captured:
        raise ValueError("batch observation time must equal the actual capture time")
    if observed > datetime.now(timezone.utc):
        raise ValueError("observation timestamp cannot be in the future")
    if batch.provider_id != authorization.source_name:
        raise PermissionError("provider identity does not match capture authorization")
    if batch.provider_id not in authorized_providers:
        raise PermissionError("provider is not in the active provider allowlist")

    observations = tuple(
        {
            "source_name": batch.provider_id,
            "source_record_id": record.source_record_id,
            "competition": record.competition,
            "observed_at_utc": captured,
            "collector_version": batch.collector_version,
            "source_endpoint": batch.source_endpoint,
            "raw_payload": batch.raw_payload,
            "provider_revision": batch.provider_revision,
            "result_state": record.result_state,
            "kickoff_at_utc": record.kickoff_at_utc,
            "response_status": batch.response_status,
            "response_headers": batch.response_headers,
        }
        for record in batch.records
    )
    return ledger.append_authorized_observations_batch(
        authorization=authorization, observations=observations
    )


@dataclass(frozen=True, slots=True)
class ProviderMarketSnapshot:
    """Offers and raw evidence parsed from one and the same provider response."""

    offers: tuple[ProviderMarketOffer, ...]
    observation: ProviderObservationBatch

    def __post_init__(self) -> None:
        if not self.offers:
            raise ValueError("provider snapshot must contain market offers")
        if any(not isinstance(offer, ProviderMarketOffer) for offer in self.offers):
            raise TypeError("snapshot offers must be ProviderMarketOffer instances")
        if any(offer.provider != self.observation.provider_id for offer in self.offers):
            raise ValueError("snapshot offers must belong to the observation provider")
        offer_ids = [offer.external_market_id for offer in self.offers]
        if len(set(offer_ids)) != len(offer_ids):
            raise ValueError("snapshot offers must have unique external market IDs")
        if any(offer.source_observed_at is None for offer in self.offers):
            raise ValueError("every snapshot offer must include a source observation timestamp")
        source_ids = {record.source_record_id for record in self.observation.records}
        if not set(offer_ids).issubset(source_ids):
            raise ValueError("every offer must map to a source record in the captured response")
