"""Fail-closed provider contract and bounded retry policy.

This module describes approved provider capabilities; it does not fetch data,
authenticate to a provider, or activate a provider by itself.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from urllib.parse import urlparse


class ProviderLifecycle(str, Enum):
    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    SUSPENDED = "suspended"
    REVOKED = "revoked"


class AuthenticationMode(str, Enum):
    NONE = "none"
    API_KEY = "api_key"
    OAUTH2 = "oauth2"
    MUTUAL_TLS = "mutual_tls"
    SIGNED_PAYLOAD = "signed_payload"


class TimestampSemantics(str, Enum):
    UTC_TIMESTAMP = "utc_timestamp"
    DATE_ONLY = "date_only"
    UNIX_EPOCH_SECONDS = "unix_epoch_seconds"


class ProviderFailure(str, Enum):
    TIMEOUT = "timeout"
    TEMPORARY_DNS = "temporary_dns"
    RATE_LIMITED = "rate_limited"
    UPSTREAM_5XX = "upstream_5xx"
    AUTHENTICATION = "authentication"
    PERMISSION = "permission"
    SIGNATURE_INVALID = "signature_invalid"
    UNKNOWN_KEY = "unknown_key"
    SCHEMA_DRIFT = "schema_drift"
    CHRONOLOGY_INVALID = "chronology_invalid"
    SOURCE_CONFLICT = "source_conflict"
    MALFORMED_RESPONSE = "malformed_response"


@dataclass(frozen=True, slots=True)
class RetryDecision:
    retry: bool
    attempt: int
    delay_seconds: float
    reason: str


@dataclass(frozen=True, slots=True)
class BoundedRetryPolicy:
    """Retry only transient transport/service failures, with a hard attempt cap."""

    max_attempts: int = 3
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 30.0

    def __post_init__(self) -> None:
        if not 1 <= self.max_attempts <= 5:
            raise ValueError("max_attempts must be between 1 and 5")
        if self.base_delay_seconds <= 0:
            raise ValueError("base_delay_seconds must be positive")
        if self.max_delay_seconds < self.base_delay_seconds:
            raise ValueError("max_delay_seconds cannot be below base_delay_seconds")

    def decide(
        self,
        failure: ProviderFailure,
        *,
        attempt: int,
        retry_after_seconds: float | None = None,
    ) -> RetryDecision:
        if attempt < 1:
            raise ValueError("attempt is 1-based and must be positive")
        transient = {
            ProviderFailure.TIMEOUT,
            ProviderFailure.TEMPORARY_DNS,
            ProviderFailure.RATE_LIMITED,
            ProviderFailure.UPSTREAM_5XX,
        }
        if failure not in transient:
            return RetryDecision(False, attempt, 0.0, "non_retryable_failure")
        if attempt >= self.max_attempts:
            return RetryDecision(False, attempt, 0.0, "retry_limit_reached")
        exponential = min(
            self.max_delay_seconds,
            self.base_delay_seconds * (2 ** (attempt - 1)),
        )
        if retry_after_seconds is not None:
            if retry_after_seconds < 0:
                raise ValueError("retry_after_seconds cannot be negative")
            exponential = max(exponential, min(retry_after_seconds, self.max_delay_seconds))
        return RetryDecision(True, attempt, exponential, "transient_failure")


@dataclass(frozen=True, slots=True)
class ProviderContract:
    provider_id: str
    display_name: str
    lifecycle: ProviderLifecycle
    official_documentation_url: str
    terms_url: str
    authentication: AuthenticationMode
    timestamp_semantics: TimestampSemantics
    schema_version: str
    canonicalization_profile: str
    rate_limit_requests: int
    rate_limit_window_seconds: int
    max_pages: int
    max_records_per_page: int
    max_staleness_seconds: int
    signature_algorithm: str | None = None
    signature_scope: str | None = None
    approval_reference: str | None = None

    def __post_init__(self) -> None:
        for field_name in ("provider_id", "display_name", "schema_version", "canonicalization_profile"):
            if not getattr(self, field_name).strip():
                raise ValueError(f"{field_name} must be non-empty")
        for field_name in ("official_documentation_url", "terms_url"):
            parsed = urlparse(getattr(self, field_name))
            if parsed.scheme != "https" or not parsed.netloc:
                raise ValueError(f"{field_name} must be an HTTPS URL")
        if self.canonicalization_profile not in {"json-c14n-v1", "payload-json-v1"}:
            raise ValueError("unsupported canonicalization_profile")
        if min(self.rate_limit_requests, self.rate_limit_window_seconds,
               self.max_pages, self.max_records_per_page, self.max_staleness_seconds) <= 0:
            raise ValueError("rate, pagination, and freshness limits must be positive")
        if self.authentication is AuthenticationMode.SIGNED_PAYLOAD:
            if self.signature_algorithm != "Ed25519":
                raise ValueError("signed_payload requires explicit Ed25519 algorithm")
            if self.signature_scope not in {"payload-json-v1", "provider-bound-json-v1"}:
                raise ValueError("signed_payload requires an explicitly supported signature scope")
        elif self.signature_algorithm is not None or self.signature_scope is not None:
            raise ValueError("signature metadata is valid only for signed_payload authentication")
        if self.lifecycle is ProviderLifecycle.APPROVED and not self.approval_reference:
            raise ValueError("approved provider contract requires an approval_reference")

    @property
    def is_eligible_for_ingestion(self) -> bool:
        """Eligibility is a configuration gate, not proof of provider authenticity."""
        return self.lifecycle is ProviderLifecycle.APPROVED and bool(self.approval_reference)

    def require_adapter_eligibility(self, adapter: object) -> None:
        """Fail closed unless an approved contract matches the adapter source ID.

        This checks configuration consistency only. It does not establish that
        an adapter's remote endpoint or upstream data is authentic.
        """
        if not self.is_eligible_for_ingestion:
            raise PermissionError("provider contract is not approved for ingestion")
        adapter_source_id = getattr(adapter, "source_id", None)
        if not isinstance(adapter_source_id, str) or not adapter_source_id.strip():
            raise ValueError("adapter must expose a non-empty source_id")
        if adapter_source_id != self.provider_id:
            raise PermissionError("adapter source_id does not match provider contract")
