"""Provider-neutral orchestration for explicitly authorized prospective captures.

This module defines contracts only. It ships no HTTP client, provider adapter,
credentials, scheduler, or provider registration. The registry starts empty.
"""
from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol
from urllib.parse import urlparse

from omegaplus_engine.data.observation_ledger import ObservationLedger


@dataclass(frozen=True, slots=True)
class CaptureRequest:
    """One record-level request delegated to a registered provider adapter."""

    source_record_id: str
    endpoint: str
    purpose: str
    kickoff_at_utc: datetime | None = None

    def __post_init__(self) -> None:
        if not self.source_record_id.strip():
            raise ValueError("source_record_id cannot be empty")
        if not self.purpose.strip():
            raise ValueError("purpose cannot be empty")
        parsed = urlparse(self.endpoint)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("endpoint must be an HTTPS URL without embedded credentials")
        if self.kickoff_at_utc is not None:
            _require_aware(self.kickoff_at_utc, "kickoff_at_utc")


@dataclass(frozen=True, slots=True)
class CapturedHttpResponse:
    """Unparsed response envelope returned by a provider adapter."""

    status: int
    headers: Mapping[str, str]
    body: bytes
    provider_revision: str | None = None
    result_state: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderCaptureGrant:
    """Explicit, externally reviewed authorization supplied by the operator.

    Reference strings are audit pointers, not cryptographic proof. The caller
    must verify the underlying agreement and rights review before construction.
    """

    provider_name: str
    approval_reference: str
    rights_review_reference: str
    allowed_hosts: frozenset[str]
    permitted_purposes: frozenset[str]
    valid_from_utc: datetime
    valid_until_utc: datetime

    def __post_init__(self) -> None:
        for value, field in (
            (self.provider_name, "provider_name"),
            (self.approval_reference, "approval_reference"),
            (self.rights_review_reference, "rights_review_reference"),
        ):
            if not value.strip():
                raise ValueError(f"{field} cannot be empty")
        if not self.allowed_hosts or not self.permitted_purposes:
            raise ValueError("grant must specify allowed_hosts and permitted_purposes")
        _require_aware(self.valid_from_utc, "valid_from_utc")
        _require_aware(self.valid_until_utc, "valid_until_utc")
        if self.valid_until_utc <= self.valid_from_utc:
            raise ValueError("valid_until_utc must be later than valid_from_utc")
        normalized_hosts = frozenset(host.strip().lower().rstrip(".") for host in self.allowed_hosts)
        if any(not host for host in normalized_hosts):
            raise ValueError("allowed_hosts cannot contain empty values")
        object.__setattr__(self, "allowed_hosts", normalized_hosts)


class CaptureProvider(Protocol):
    """Adapter contract; implementations are supplied separately and explicitly."""

    @property
    def provider_name(self) -> str: ...

    def fetch(self, request: CaptureRequest) -> CapturedHttpResponse: ...


@dataclass(frozen=True, slots=True)
class CaptureReceipt:
    provider_name: str
    observation_id: int
    observed_at_utc: datetime
    payload_sha256: str
    response_status: int


class ProviderNotRegisteredError(RuntimeError):
    """Raised when no explicitly registered adapter exists for a provider."""


class CaptureAuthorizationError(PermissionError):
    """Raised when a provider grant does not cover the requested capture."""


def _require_aware(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")


class CaptureOrchestrator:
    """Authorize, fetch and persist raw responses before any downstream parsing.

    No provider is available until an adapter and an externally reviewed grant
    are explicitly registered by the application operator.
    """

    def __init__(
        self,
        ledger: ObservationLedger,
        *,
        collector_version: str,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not collector_version.strip():
            raise ValueError("collector_version cannot be empty")
        self._ledger = ledger
        self._collector_version = collector_version
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._providers: dict[str, tuple[CaptureProvider, ProviderCaptureGrant]] = {}

    @property
    def registered_provider_names(self) -> tuple[str, ...]:
        return tuple(sorted(self._providers))

    def register_provider(
        self, provider: CaptureProvider, grant: ProviderCaptureGrant
    ) -> None:
        """Register an adapter only alongside an explicit authorization grant."""
        name = provider.provider_name.strip()
        if not name or name != grant.provider_name:
            raise ValueError("provider name must match the authorization grant")
        if name in self._providers:
            raise ValueError(f"provider {name!r} is already registered")
        provider_hosts = getattr(provider, "allowed_hosts", None)
        if provider_hosts is not None and frozenset(provider_hosts) != grant.allowed_hosts:
            raise ValueError("provider HTTP host allowlist must exactly match the registered capture grant")
        self._providers[name] = (provider, grant)

    def capture(self, provider_name: str, request: CaptureRequest) -> CaptureReceipt:
        """Fetch and append the exact response bytes before returning to callers."""
        registered = self._providers.get(provider_name)
        if registered is None:
            raise ProviderNotRegisteredError(
                f"provider {provider_name!r} is not registered; no provider is assumed available"
            )
        provider, grant = registered
        request_started_at = self._clock()
        _require_aware(request_started_at, "clock result")
        self._authorize(grant, request, request_started_at)

        response = provider.fetch(request)
        if not isinstance(response, CapturedHttpResponse):
            raise TypeError("provider fetch() must return CapturedHttpResponse")
        if type(response.status) is not int or not 100 <= response.status <= 599:
            raise ValueError("provider response status must be an HTTP status from 100 to 599")
        if not isinstance(response.body, bytes):
            raise TypeError("provider response body must be raw bytes")

        observed_at = self._clock()
        _require_aware(observed_at, "clock result")
        if observed_at.astimezone(timezone.utc) < request_started_at.astimezone(timezone.utc):
            raise ValueError("capture receipt time cannot precede request authorization time")
        observation_id = self._ledger.append_observation(
            source_name=provider.provider_name,
            source_record_id=request.source_record_id,
            observed_at_utc=observed_at,
            collector_version=self._collector_version,
            source_endpoint=request.endpoint,
            raw_payload=response.body,
            provider_revision=response.provider_revision,
            result_state=response.result_state,
            kickoff_at_utc=request.kickoff_at_utc,
            response_status=response.status,
            response_headers=response.headers,
            approval_reference=grant.approval_reference,
            rights_review_reference=grant.rights_review_reference,
            authorization_valid_from_utc=grant.valid_from_utc,
            authorization_valid_until_utc=grant.valid_until_utc,
        )
        return CaptureReceipt(
            provider_name=provider.provider_name,
            observation_id=observation_id,
            observed_at_utc=observed_at.astimezone(timezone.utc),
            payload_sha256=hashlib.sha256(response.body).hexdigest(),
            response_status=response.status,
        )

    @staticmethod
    def _authorize(
        grant: ProviderCaptureGrant, request: CaptureRequest, at: datetime
    ) -> None:
        parsed = urlparse(request.endpoint)
        host = (parsed.hostname or "").lower().rstrip(".")
        instant = at.astimezone(timezone.utc)
        if host not in grant.allowed_hosts:
            raise CaptureAuthorizationError("endpoint host is outside the approved host allowlist")
        if request.purpose not in grant.permitted_purposes:
            raise CaptureAuthorizationError("capture purpose is outside the approved grant")
        if not (
            grant.valid_from_utc.astimezone(timezone.utc)
            <= instant
            < grant.valid_until_utc.astimezone(timezone.utc)
        ):
            raise CaptureAuthorizationError("provider authorization is not valid at request time")
