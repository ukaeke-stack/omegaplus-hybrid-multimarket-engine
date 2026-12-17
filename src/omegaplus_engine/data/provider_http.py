"""Bounded, GET-only HTTP transport for archive-first provider ingestion.

The transport returns unmodified response bytes. It does not parse payloads or
write credentials/headers into archive metadata. Provider activation remains
subject to the source registry and applicable data-use approvals.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import time
from typing import Callable, Mapping, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import socket

from omegaplus_engine.data.raw_adapters import RawProviderResponse


@dataclass(frozen=True, slots=True)
class ProviderHttpConfig:
    timeout_seconds: float = 15.0
    max_attempts: int = 3
    backoff_base_seconds: float = 0.5
    backoff_max_seconds: float = 8.0
    retryable_statuses: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})

    def __post_init__(self) -> None:
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.max_attempts < 1 or self.max_attempts > 8:
            raise ValueError("max_attempts must be between 1 and 8")
        if self.backoff_base_seconds < 0 or self.backoff_max_seconds < 0:
            raise ValueError("backoff values cannot be negative")
        if self.backoff_max_seconds < self.backoff_base_seconds:
            raise ValueError("backoff_max_seconds must be >= backoff_base_seconds")


@dataclass(frozen=True, slots=True)
class HttpResult:
    status_code: int
    body: bytes
    headers: Mapping[str, str]


class HttpTransport(Protocol):
    def get(self, url: str, *, timeout_seconds: float) -> HttpResult:
        """Perform one GET and return its exact response body."""


class UrllibHttpTransport:
    """Small standard-library transport; redirects retain urllib defaults."""

    def get(self, url: str, *, timeout_seconds: float) -> HttpResult:
        request = Request(url, method="GET", headers={"User-Agent": "OMEGAPLUS-data-ingestion/1"})
        try:
            with urlopen(request, timeout=timeout_seconds) as response:
                return HttpResult(
                    status_code=response.status,
                    body=response.read(),
                    headers=dict(response.headers.items()),
                )
        except HTTPError as exc:
            # HTTPError is also a readable response; preserve status and headers.
            return HttpResult(
                status_code=exc.code,
                body=exc.read(),
                headers=dict(exc.headers.items()) if exc.headers else {},
            )


class ProviderHttpError(RuntimeError):
    """Sanitized transport failure; deliberately excludes URL and headers."""


class RetryingProviderHttpClient:
    """GET client with bounded retries and injectable transport/sleeper."""

    def __init__(
        self,
        *,
        source_id: str,
        transport: HttpTransport | None = None,
        config: ProviderHttpConfig | None = None,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        if not source_id or not source_id.strip():
            raise ValueError("source_id must be non-empty")
        self.source_id = source_id.strip()
        self.transport = transport or UrllibHttpTransport()
        self.config = config or ProviderHttpConfig()
        self.sleep = sleep
        self.now = now

    @staticmethod
    def _header(headers: Mapping[str, str], name: str) -> str | None:
        for key, value in headers.items():
            if key.lower() == name.lower():
                return str(value)
        return None

    def _delay(self, attempt: int, headers: Mapping[str, str]) -> float:
        retry_after = self._header(headers, "Retry-After")
        if retry_after:
            try:
                requested = max(0.0, float(retry_after.strip()))
                return min(requested, self.config.backoff_max_seconds)
            except ValueError:
                # HTTP-date form is intentionally not interpreted in this
                # first version; bounded exponential backoff remains safe.
                pass
        return min(
            self.config.backoff_base_seconds * (2 ** (attempt - 1)),
            self.config.backoff_max_seconds,
        )

    def fetch_response(self, url: str, *, capture_id: str) -> RawProviderResponse:
        """Fetch one response and package exact bytes for ArchivedResponseAdapter."""
        if not url.lower().startswith(("https://", "http://")):
            raise ValueError("provider URL must use HTTP or HTTPS")
        last_status: int | None = None
        for attempt in range(1, self.config.max_attempts + 1):
            try:
                result = self.transport.get(url, timeout_seconds=self.config.timeout_seconds)
            except (TimeoutError, socket.timeout, URLError, OSError) as exc:
                if attempt >= self.config.max_attempts:
                    raise ProviderHttpError(
                        f"provider request failed after {attempt} attempts ({type(exc).__name__})"
                    ) from None
                self.sleep(self._delay(attempt, {}))
                continue

            if 200 <= result.status_code < 300:
                if not isinstance(result.body, bytes) or not result.body:
                    raise ProviderHttpError("provider returned an empty or invalid response body")
                content_type = self._header(result.headers, "Content-Type") or "application/octet-stream"
                retrieved = self.now()
                if retrieved.tzinfo is None or retrieved.utcoffset() is None:
                    raise ValueError("clock must return a timezone-aware datetime")
                return RawProviderResponse(
                    capture_id=capture_id,
                    body=result.body,
                    content_type=content_type,
                    retrieved_at_utc=retrieved.astimezone(timezone.utc),
                    metadata={"http_status": result.status_code},
                )

            last_status = result.status_code
            if result.status_code not in self.config.retryable_statuses:
                raise ProviderHttpError(f"provider returned non-retryable HTTP status {result.status_code}")
            if attempt >= self.config.max_attempts:
                break
            self.sleep(self._delay(attempt, result.headers))

        raise ProviderHttpError(
            f"provider request exhausted {self.config.max_attempts} attempts"
            + (f" (last HTTP status {last_status})" if last_status is not None else "")
        )
