"""Explicit provider contract metadata and approval state.

A contract describes how an adapter is permitted to interpret a provider feed;
it does not itself prove that the provider is truthful or that credentials work.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from urllib.parse import urlparse


class AuthenticationMode(str, Enum):
    NONE = "none"
    API_KEY = "api_key"
    BEARER_TOKEN = "bearer_token"
    OAUTH2 = "oauth2"
    HMAC_SIGNATURE = "hmac_signature"


class ProviderLifecycle(str, Enum):
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    SUSPENDED = "suspended"
    REVOKED = "revoked"


class TimestampSemantics(str, Enum):
    UTC_TIMESTAMP = "utc_timestamp"
    DATE_ONLY = "date_only"
    UNIX_EPOCH_SECONDS = "unix_epoch_seconds"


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
    approval_reference: str | None = None

    def __post_init__(self) -> None:
        for field in ("provider_id", "display_name", "schema_version", "canonicalization_profile"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty")
        for field in ("official_documentation_url", "terms_url"):
            value = getattr(self, field)
            parsed = urlparse(value)
            if parsed.scheme != "https" or not parsed.netloc:
                raise ValueError(f"{field} must be an HTTPS URL")
        for field in ("rate_limit_requests", "rate_limit_window_seconds", "max_pages",
                      "max_records_per_page", "max_staleness_seconds"):
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{field} must be a positive integer")
        if self.lifecycle is ProviderLifecycle.APPROVED and not (
            isinstance(self.approval_reference, str) and self.approval_reference.strip()
        ):
            raise ValueError("approved providers require an approval_reference")
