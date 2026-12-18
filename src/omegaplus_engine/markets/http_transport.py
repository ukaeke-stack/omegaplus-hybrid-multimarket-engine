"""Bounded, HTTPS-only JSON transport for approved provider adapters."""
from __future__ import annotations

import json
import math
import socket
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


@dataclass(frozen=True, slots=True)
class ProviderJSONResponse:
    """Parsed JSON plus exact response bytes and response metadata."""

    payload: Any
    raw_body: bytes
    status_code: int
    headers: tuple[tuple[str, str], ...]


class ProviderHTTPError(RuntimeError):
    """HTTP failure exposing only a status code, never a response body."""

    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        super().__init__(f"provider returned HTTP {status_code}")


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_https_json(
    url: str,
    *,
    timeout_seconds: float,
    headers: dict[str, str] | None = None,
    method: str = "GET",
    body: bytes | None = None,
    max_response_bytes: int = 2_000_000,
    return_response: bool = False,
) -> Any:
    """Fetch JSON over HTTPS with bounded socket timeout and response size.

    When return_response is true, retain the exact bytes and safe response
    metadata needed for point-in-time evidence capture. The timeout is a
    per-blocking-I/O socket timeout, not a hard deadline for caller code.
    """
    if not isinstance(url, str) or not url.strip():
        raise ValueError("provider URL must be non-empty")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("provider URL must be HTTPS and contain no embedded credentials")
    if parsed.fragment:
        raise ValueError("provider URL must not contain a fragment")
    if (isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds) or timeout_seconds <= 0):
        raise ValueError("timeout_seconds must be finite and positive")
    if (isinstance(max_response_bytes, bool) or not isinstance(max_response_bytes, int)
            or max_response_bytes < 1 or max_response_bytes > 10_000_000):
        raise ValueError("max_response_bytes must be between 1 and 10000000")
    if method not in ("GET", "POST"):
        raise ValueError("provider method must be GET or POST")
    if body is not None and not isinstance(body, bytes):
        raise TypeError("provider request body must be bytes")
    safe_headers: dict[str, str] = {"Accept": "application/json"}
    for key, value in (headers or {}).items():
        if (not isinstance(key, str) or not key or not isinstance(value, str)
                or any(ch in key + value for ch in "\r\n")):
            raise ValueError("provider headers must be valid single-line strings")
        safe_headers[key] = value
    request = Request(url, data=body, headers=safe_headers, method=method)
    opener = build_opener(_NoRedirectHandler())
    try:
        with opener.open(request, timeout=float(timeout_seconds)) as response:
            status = int(getattr(response, "status", 200))
            if not 200 <= status < 300:
                raise ProviderHTTPError(status)
            content_length = response.headers.get("Content-Length")
            if content_length is not None:
                try:
                    if int(content_length) > max_response_bytes:
                        raise ValueError("provider response exceeds configured size limit")
                except ValueError as exc:
                    if "exceeds configured" in str(exc):
                        raise
                    raise ValueError("provider returned an invalid Content-Length") from exc
            raw = response.read(max_response_bytes + 1)
            response_headers = tuple(
                (str(key), str(value)) for key, value in response.headers.items()
                if str(key).lower() not in {"set-cookie", "authorization", "proxy-authorization"}
            )
    except HTTPError as exc:
        if 300 <= exc.code < 400:
            raise ValueError("provider redirects are not followed") from None
        raise ProviderHTTPError(int(exc.code)) from None
    except URLError as exc:
        if isinstance(exc.reason, (socket.timeout, TimeoutError)):
            raise TimeoutError("provider request timed out") from None
        raise ConnectionError("provider connection failed") from None
    except socket.timeout:
        raise TimeoutError("provider request timed out") from None
    if len(raw) > max_response_bytes:
        raise ValueError("provider response exceeds configured size limit")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("provider response is not valid UTF-8 JSON") from None
    if return_response:
        return ProviderJSONResponse(payload, raw, status, response_headers)
    return payload
