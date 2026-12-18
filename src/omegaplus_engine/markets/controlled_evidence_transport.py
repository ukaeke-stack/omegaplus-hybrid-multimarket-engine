"""Bounded, opt-in transport boundary for registered provider evidence.

No default network client is supplied. Callers must inject an explicitly
permitted fetcher; this layer enforces URL, size, timeout, host pacing and
retry scheduling before passing snapshots to the deterministic classifier.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable
from urllib.parse import urlparse

from .provider_evidence_verification import EvidenceProbe, EvidenceVerification, classify_evidence_probe


@dataclass(frozen=True, slots=True)
class EvidenceTransportPolicy:
    permitted_hosts: frozenset[str]
    timeout_seconds: float = 8.0
    max_response_bytes: int = 1_000_000
    min_host_interval_seconds: int = 60
    max_retry_delay_seconds: int = 3600

    def __post_init__(self) -> None:
        if not self.permitted_hosts or any(not h or h != h.lower() for h in self.permitted_hosts):
            raise ValueError("permitted_hosts must contain lowercase hostnames")
        if self.timeout_seconds <= 0 or self.timeout_seconds > 30:
            raise ValueError("timeout_seconds must be in (0, 30]")
        if self.max_response_bytes < 1 or self.max_response_bytes > 5_000_000:
            raise ValueError("max_response_bytes must be between 1 and 5000000")
        if self.min_host_interval_seconds < 1:
            raise ValueError("min_host_interval_seconds must be positive")
        if self.max_retry_delay_seconds < 1 or self.max_retry_delay_seconds > 86400:
            raise ValueError("max_retry_delay_seconds must be between 1 and 86400")


@dataclass(frozen=True, slots=True)
class TransportResponse:
    final_url: str
    status_code: int | None
    content_type: str | None
    body: bytes | None
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class EvidenceTransportResult:
    probe: EvidenceProbe | None
    verification: EvidenceVerification | None
    disposition: str
    retry_eligible_at_utc: datetime | None
    safe_code: str | None


Fetcher = Callable[..., TransportResponse]


class ControlledEvidenceTransport:
    """One-shot fetch coordinator; retries are returned to an external scheduler."""

    def __init__(self, policy: EvidenceTransportPolicy, fetcher: Fetcher) -> None:
        if not callable(fetcher):
            raise ValueError("an explicitly supplied fetcher is required")
        self.policy = policy
        self.fetcher = fetcher
        self._last_request_by_host: dict[str, datetime] = {}
        self._failure_count_by_url: dict[str, int] = {}

    def verify_once(
        self, registered_url: str, *, baseline_fingerprint: str | None,
        now_utc: datetime,
    ) -> EvidenceTransportResult:
        if now_utc.tzinfo is None or now_utc.utcoffset() is None:
            raise ValueError("now_utc must be timezone-aware")
        now = now_utc.astimezone(timezone.utc)
        try:
            parsed = urlparse(registered_url)
            host = (parsed.hostname or "").lower()
            valid = (
                parsed.scheme == "https" and bool(host)
                and parsed.username is None and parsed.password is None
                and not parsed.query and not parsed.fragment
                and host in self.policy.permitted_hosts
            )
        except (TypeError, ValueError):
            valid, host = False, ""
        if not valid:
            return EvidenceTransportResult(None, None, "rejected", None, "url_not_permitted")

        last = self._last_request_by_host.get(host)
        if last is not None:
            eligible = last + timedelta(seconds=self.policy.min_host_interval_seconds)
            if now < eligible:
                return EvidenceTransportResult(None, None, "deferred", eligible, "host_rate_limited")

        # Record before calling: a failing fetcher cannot be hammered by repeated calls.
        self._last_request_by_host[host] = now
        try:
            response = self.fetcher(
                registered_url,
                timeout_seconds=self.policy.timeout_seconds,
                max_response_bytes=self.policy.max_response_bytes,
            )
            if not isinstance(response, TransportResponse):
                raise TypeError("fetcher returned an invalid response")
        except TimeoutError:
            response = TransportResponse(registered_url, None, None, None, "timeout")
        except Exception:
            # Do not persist exception text; it may contain credentials or response data.
            response = TransportResponse(registered_url, None, None, None, "connection_error")

        if response.body is not None and len(response.body) > self.policy.max_response_bytes:
            response = TransportResponse(response.final_url, response.status_code,
                                         response.content_type, None, "response_too_large")
        probe = EvidenceProbe(
            registered_url=registered_url,
            final_url=response.final_url,
            status_code=response.status_code,
            content_type=response.content_type,
            body=response.body,
            baseline_fingerprint=baseline_fingerprint,
            error_code=response.error_code,
        )
        verification = classify_evidence_probe(probe)
        if verification.outcome.value == "unavailable":
            count = self._failure_count_by_url.get(registered_url, 0) + 1
            self._failure_count_by_url[registered_url] = count
            delay = min(2 ** min(count, 20), self.policy.max_retry_delay_seconds)
            retry_at = now + timedelta(seconds=delay)
            return EvidenceTransportResult(probe, verification, "retry_scheduled", retry_at,
                                           verification.failure_code)
        self._failure_count_by_url.pop(registered_url, None)
        return EvidenceTransportResult(probe, verification, "classified", None,
                                       verification.failure_code)
