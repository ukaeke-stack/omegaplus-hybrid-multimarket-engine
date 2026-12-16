"""Real HTTPS capture adapter using Python's standard-library HTTP stack.

Credentials are read from the process environment and are never written to the
observation ledger. Redirects are restricted to the provider's approved hosts.
"""
from __future__ import annotations

import os
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from omegaplus_engine.data.capture_orchestration import (
    CaptureRequest,
    CapturedHttpResponse,
)


class _ApprovedRedirectHandler(HTTPRedirectHandler):
    def __init__(self, allowed_hosts: frozenset[str]) -> None:
        super().__init__()
        self._allowed_hosts = allowed_hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlparse(newurl)
        host = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme != "https" or host not in self._allowed_hosts or parsed.port not in (None, 443):
            raise HTTPError(
                req.full_url, code, "redirect target is outside the approved HTTPS host allowlist",
                headers, fp,
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class UrllibCaptureProvider:
    """Fetch raw HTTPS responses from a configured provider endpoint.

    The provider name and host allowlist must match the grant registered with
    CaptureOrchestrator. A bearer token is optional and is resolved from the
    named environment variable at request time, not constructor time.
    """

    def __init__(
        self,
        provider_name: str,
        *,
        allowed_hosts: set[str] | frozenset[str],
        bearer_token_env: str | None = None,
        timeout_seconds: float = 20.0,
        max_response_bytes: int = 5_000_000,
        user_agent: str = "OMEGAPLUS-Data-Capture/1.0",
    ) -> None:
        if not isinstance(provider_name, str) or not provider_name.strip():
            raise ValueError("provider_name must be non-empty")
        if not isinstance(allowed_hosts, (set, frozenset)):
            raise TypeError("allowed_hosts must be a set or frozenset of hostnames")
        normalized = frozenset(
            host.strip().lower().rstrip(".") for host in allowed_hosts
            if isinstance(host, str) and host.strip()
        )
        if not normalized or len(normalized) != len(allowed_hosts):
            raise ValueError("allowed_hosts must contain non-empty hostnames")
        if bearer_token_env is not None and (
            not isinstance(bearer_token_env, str) or not bearer_token_env.strip()
        ):
            raise ValueError("bearer_token_env must be a non-empty environment variable name")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or not 1 <= timeout_seconds <= 120:
            raise ValueError("timeout_seconds must be between 1 and 120")
        if isinstance(max_response_bytes, bool) or not isinstance(max_response_bytes, int) or max_response_bytes < 1:
            raise ValueError("max_response_bytes must be a positive integer")
        if not isinstance(user_agent, str) or not user_agent.strip() or "\r" in user_agent or "\n" in user_agent:
            raise ValueError("user_agent must be a non-empty single-line string")
        self._provider_name = provider_name.strip()
        self._allowed_hosts = normalized
        self._bearer_token_env = bearer_token_env.strip() if bearer_token_env else None
        self._timeout = float(timeout_seconds)
        self._max_bytes = max_response_bytes
        self._user_agent = user_agent

    @property
    def provider_name(self) -> str:
        return self._provider_name

    @property
    def allowed_hosts(self) -> frozenset[str]:
        return self._allowed_hosts

    def fetch(self, request: CaptureRequest) -> CapturedHttpResponse:
        if not isinstance(request, CaptureRequest):
            raise TypeError("request must be a CaptureRequest")
        parsed = urlparse(request.endpoint)
        host = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme != "https" or host not in self._allowed_hosts or parsed.port not in (None, 443):
            raise ValueError("request endpoint is outside the provider HTTPS host allowlist")
        sensitive_query_names = {
            "api_key", "apikey", "access_token", "token", "authorization", "key", "password"
        }
        if any(name.casefold() in sensitive_query_names for name, _ in parse_qsl(parsed.query, keep_blank_values=True)):
            raise ValueError("credentials must be supplied through environment-backed headers, not URL query parameters")

        headers = {
            "Accept": "application/json, text/csv;q=0.9, application/xml;q=0.8, */*;q=0.1",
            "User-Agent": self._user_agent,
        }
        if self._bearer_token_env:
            token = os.environ.get(self._bearer_token_env, "").strip()
            if not token:
                raise RuntimeError(
                    f"required provider credential environment variable is missing: {self._bearer_token_env}"
                )
            if "\r" in token or "\n" in token:
                raise ValueError("provider bearer token must be a single-line value")
            headers["Authorization"] = f"Bearer {token}"

        outbound = Request(request.endpoint, headers=headers, method="GET")
        opener = build_opener(_ApprovedRedirectHandler(self._allowed_hosts))
        try:
            response = opener.open(outbound, timeout=self._timeout)
        except HTTPError as error:
            response = error

        try:
            declared_length = response.headers.get("Content-Length")
            if declared_length:
                try:
                    length = int(declared_length)
                except ValueError as exc:
                    raise ValueError("provider Content-Length must be an integer") from exc
                if length < 0:
                    raise ValueError("provider Content-Length cannot be negative")
                if length > self._max_bytes:
                    raise ValueError("provider response exceeds max_response_bytes")
            body = response.read(self._max_bytes + 1)
            if len(body) > self._max_bytes:
                raise ValueError("provider response exceeds max_response_bytes")
            if not body:
                raise ValueError("provider returned an empty response body")
            response_headers = dict(response.headers.items())
            status = response.getcode()
        finally:
            response.close()

        return CapturedHttpResponse(
            status=status,
            headers=response_headers,
            body=body,
            provider_revision=response.headers.get("ETag") or response.headers.get("Last-Modified"),
            result_state=response.headers.get("X-Result-State"),
        )
