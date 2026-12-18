"""Reviewed provider contract metadata and declared timestamp semantics."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from urllib.parse import urlparse


class TimestampSemantics(str, Enum):
    UTC_TIMESTAMP = "utc_timestamp"
    DATE_ONLY = "date_only"
    UNIX_EPOCH_SECONDS = "unix_epoch_seconds"


class AuthenticationMode(str, Enum):
    NONE = "none"
    API_KEY = "api_key"
    OAUTH2 = "oauth2"
    SIGNED_REQUEST = "signed_request"


class ProviderLifecycle(str, Enum):
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    SUSPENDED = "suspended"
    REVOKED = "revoked"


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
        for name in (
            "provider_id", "display_name", "schema_version",
            "canonicalization_profile",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        for name in ("official_documentation_url", "terms_url"):
            value = getattr(self, name)
            parsed = urlparse(value) if isinstance(value, str) else None
            if parsed is None or parsed.scheme != "https" or not parsed.netloc:
                raise ValueError(f"{name} must be an HTTPS URL")
        for name in (
            "rate_limit_requests", "rate_limit_window_seconds",
            "max_pages", "max_records_per_page", "max_staleness_seconds",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        if self.lifecycle is ProviderLifecycle.APPROVED:
            if not isinstance(self.approval_reference, str) or not self.approval_reference.strip():
                raise ValueError("approved providers require an approval_reference")
