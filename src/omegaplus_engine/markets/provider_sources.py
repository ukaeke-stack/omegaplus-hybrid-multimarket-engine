"""Fail-closed provider discovery, due diligence, and feed-error policy.

Candidate discovery is not provider authorization. Search results and vendor
claims are untrusted until documented rights, API capability, and temporal
evidence are reviewed and explicitly approved.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from collections.abc import Iterable
from typing import Protocol
from urllib.parse import urlparse


def _https(value: str, field: str) -> None:
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError(f"{field} must be an HTTPS URL")


class RightsStatus(StrEnum):
    UNREVIEWED = "unreviewed"
    APPROVED = "approved"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class ProviderSourceCandidate:
    """Evidence collected about a possible football-data provider."""

    provider_id: str
    display_name: str
    discovery_reference: str
    official_api_documentation: str
    terms_reference: str
    rights_status: RightsStatus = RightsStatus.UNREVIEWED
    api_access_verified: bool = False
    commercial_use_rights_confirmed: bool = False
    stable_record_ids: bool = False
    timezone_aware_kickoff: bool = False
    result_publication_timestamps: bool = False
    immutable_point_in_time_snapshots: bool = False
    correction_history: bool = False
    retention_rights_confirmed: bool = False
    redistribution_rights_confirmed: bool = False
    approved_by: str | None = None
    reviewed_at: datetime | None = None

    def __post_init__(self) -> None:
        for field in ("provider_id", "display_name"):
            if not getattr(self, field).strip():
                raise ValueError(f"{field} cannot be empty")
        _https(self.discovery_reference, "discovery_reference")
        _https(self.official_api_documentation, "official_api_documentation")
        _https(self.terms_reference, "terms_reference")
        if self.reviewed_at is not None and (
            self.reviewed_at.tzinfo is None or self.reviewed_at.utcoffset() is None
        ):
            raise ValueError("reviewed_at must be timezone-aware")
        if self.rights_status is RightsStatus.APPROVED:
            if not self.approved_by or not self.approved_by.strip() or self.reviewed_at is None:
                raise ValueError("approved sources require reviewer identity and timestamp")

    def assessment(self) -> "ProviderSourceAssessment":
        """Return capability gates; never infer rights from public accessibility."""
        reasons: list[str] = []
        if self.rights_status is not RightsStatus.APPROVED:
            reasons.append("provider_rights_not_approved")
        if not self.api_access_verified:
            reasons.append("api_access_not_verified")
        if not self.commercial_use_rights_confirmed:
            reasons.append("commercial_use_rights_unconfirmed")
        if not self.retention_rights_confirmed:
            reasons.append("data_retention_rights_unconfirmed")
        if not self.stable_record_ids:
            reasons.append("stable_record_ids_unverified")
        if not self.timezone_aware_kickoff:
            reasons.append("timezone_aware_kickoff_unverified")
        live_capture = not reasons

        historical_reasons = list(reasons)
        if not self.result_publication_timestamps:
            historical_reasons.append("result_publication_timestamp_unavailable")
        if not self.immutable_point_in_time_snapshots:
            historical_reasons.append("immutable_point_in_time_snapshots_unavailable")
        if not self.correction_history:
            historical_reasons.append("correction_history_unavailable")

        return ProviderSourceAssessment(
            provider_id=self.provider_id,
            eligible_for_live_capture=live_capture,
            eligible_for_historical_benchmark=not historical_reasons,
            live_capture_rejection_reasons=tuple(reasons),
            historical_rejection_reasons=tuple(historical_reasons),
        )


@dataclass(frozen=True, slots=True)
class ProviderSourceAssessment:
    provider_id: str
    eligible_for_live_capture: bool
    eligible_for_historical_benchmark: bool
    live_capture_rejection_reasons: tuple[str, ...]
    historical_rejection_reasons: tuple[str, ...]


class FailureDisposition(StrEnum):
    RETRY = "retry"
    QUARANTINE = "quarantine"
    STOP_AND_REVIEW = "stop_and_review"


@dataclass(frozen=True, slots=True)
class ProviderFailureDecision:
    disposition: FailureDisposition
    error_code: str
    retryable: bool
    exclude_response_from_evidence: bool = True


def classify_provider_failure(error: BaseException) -> ProviderFailureDecision:
    """Classify feed failures without leaking response bodies or credentials.

    All failed responses are excluded from discovery/training evidence. Retryable
    failures use the polling registry's bounded backoff. Rights/authentication
    and data-integrity failures require operator review before re-enabling a feed.
    """
    status = getattr(error, "status_code", None)
    if status is None:
        status = getattr(error, "status", None)

    if isinstance(status, int):
        if status in (408, 425, 429) or 500 <= status <= 599:
            return ProviderFailureDecision(
                FailureDisposition.RETRY, f"http_{status}", True
            )
        if status in (401, 403):
            return ProviderFailureDecision(
                FailureDisposition.STOP_AND_REVIEW, f"http_{status}", False
            )
        if status in (400, 404, 409, 422):
            return ProviderFailureDecision(
                FailureDisposition.QUARANTINE, f"http_{status}", False
            )

    if isinstance(error, (TimeoutError, ConnectionError)):
        return ProviderFailureDecision(
            FailureDisposition.RETRY, type(error).__name__, True
        )
    if isinstance(error, PermissionError):
        return ProviderFailureDecision(
            FailureDisposition.STOP_AND_REVIEW, "PermissionError", False
        )
    if isinstance(error, (ValueError, TypeError, KeyError)):
        return ProviderFailureDecision(
            FailureDisposition.QUARANTINE, type(error).__name__, False
        )

    # Unknown failures are retried with bounded backoff, but never contribute
    # data in the failing cycle. Repeated failures are surfaced by provider health.
    return ProviderFailureDecision(
        FailureDisposition.RETRY, type(error).__name__[:80], True
    )



class ProviderCandidateSearchAdapter(Protocol):
    """Injected adapter for an approved public provider-directory/search source."""

    adapter_id: str

    def search_candidates(self, query: str) -> Iterable[ProviderSourceCandidate]: ...


def discover_provider_candidates(
    adapters: Iterable[ProviderCandidateSearchAdapter],
    *,
    queries: tuple[str, ...],
) -> tuple[ProviderSourceCandidate, ...]:
    """Collect untrusted leads from injected search adapters; never approve them.

    The deployment supplies the actual search connector. Returned candidates
    remain unreviewed and cannot enter feed polling until separately approved.
    """
    if not queries or any(not isinstance(query, str) or not query.strip() for query in queries):
        raise ValueError("provider discovery requires non-empty search queries")
    discovered: dict[str, ProviderSourceCandidate] = {}
    seen_adapters: set[str] = set()
    for adapter in adapters:
        adapter_id = getattr(adapter, "adapter_id", None)
        if not isinstance(adapter_id, str) or not adapter_id.strip():
            raise ValueError("provider search adapter must declare adapter_id")
        if adapter_id in seen_adapters:
            raise ValueError("duplicate provider search adapter")
        seen_adapters.add(adapter_id)
        for query in queries:
            for candidate in adapter.search_candidates(query):
                if not isinstance(candidate, ProviderSourceCandidate):
                    raise TypeError("provider search adapter returned an invalid candidate")
                prior = discovered.get(candidate.provider_id)
                if prior is not None and prior != candidate:
                    raise ValueError(
                        "discovery returned conflicting evidence for one provider identity"
                    )
                discovered[candidate.provider_id] = candidate
    return tuple(discovered[key] for key in sorted(discovered))
