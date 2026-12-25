"""Disabled-by-default prospective API-Football fixture result polling.

This adapter is deliberately separate from historical date/page backfills.
It records each actual HTTP attempt, including retryable failures, before
moving to another attempt. No network activity occurs at import time.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
import time
import uuid
from typing import Callable, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from .result_poll_ledger import ResultPollLedger


PROVIDER_ID = "api-football-results-poll"
DEFAULT_BASE_URL = "https://v3.football.api-sports.io"
_SAFE_HEADERS = {
    "content-type", "date", "etag", "last-modified", "cache-control",
    "expires", "x-request-id", "x-provider-revision",
}
_NOT_SETTLED = {"NS", "TBD", "1H", "HT", "2H", "ET", "BT", "P", "LIVE", "INT", "SUSP"}
_COMPLETED = {"FT", "AET", "PEN"}


@dataclass(frozen=True, slots=True)
class FixturePollResult:
    provider_fixture_id: str
    result_state: str
    attempts: int
    poll_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _HttpAttempt:
    status: int
    body: bytes
    headers: Mapping[str, str]


def _safe_headers(headers) -> dict[str, str]:
    safe: dict[str, str] = {}
    if headers is None:
        return safe
    for name in _SAFE_HEADERS:
        value = headers.get(name)
        if value is not None:
            safe[name] = str(value)
    return safe


def _state_from_payload(raw: bytes, provider_fixture_id: str) -> str:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid_json") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("response"), list):
        raise ValueError("invalid_response_schema")
    matches = []
    for item in payload["response"]:
        if not isinstance(item, dict):
            raise ValueError("invalid_fixture_record")
        fixture = item.get("fixture")
        if not isinstance(fixture, dict):
            raise ValueError("missing_fixture_identity")
        fixture_id = fixture.get("id")
        if isinstance(fixture_id, bool) or not isinstance(fixture_id, (int, str)):
            raise ValueError("invalid_fixture_identity")
        if str(fixture_id) == provider_fixture_id:
            matches.append(item)
    if len(matches) != 1:
        raise ValueError("fixture_identity_mismatch")
    status = matches[0]["fixture"].get("status")
    if not isinstance(status, dict) or not isinstance(status.get("short"), str):
        raise ValueError("invalid_fixture_status")
    short = status["short"].strip().upper()
    if short in _NOT_SETTLED:
        return "not_settled"
    if short in _COMPLETED:
        return "completed"
    if short == "PST":
        return "postponed"
    if short == "ABD":
        return "abandoned"
    return "unknown"


class ApiFootballFixtureResultPoller:
    """Poll one known fixture and append every transport attempt to the ledger.

    Construction is inert. Call poll_fixture explicitly only from an
    authorization- and lease-controlled worker. Each retry is a distinct
    observation with its own UUID and transport-boundary timestamps.
    """

    def __init__(
        self,
        ledger: ResultPollLedger,
        *,
        api_key: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        timeout_seconds: float = 20.0,
        max_retries: int = 2,
        opener: Callable = urlopen,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        monotonic_clock: Callable[[], int] = time.monotonic_ns,
        provider_id: str = PROVIDER_ID,
    ) -> None:
        key = api_key if api_key is not None else os.getenv("APIFOOTBALL_KEY")
        if not isinstance(key, str) or not key.strip():
            raise ValueError("API-Football key is required")
        if not isinstance(base_url, str):
            raise ValueError("base_url must be a string")
        parsed_base = urlsplit(base_url)
        if (
            parsed_base.scheme != "https"
            or parsed_base.hostname != "v3.football.api-sports.io"
            or parsed_base.username is not None
            or parsed_base.password is not None
            or parsed_base.port not in (None, 443)
            or parsed_base.path not in ("", "/")
            or parsed_base.query
            or parsed_base.fragment
        ):
            raise ValueError("base_url must be the official API-Football HTTPS origin")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 0:
            raise ValueError("max_retries must be a non-negative integer")
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise ValueError("provider_id cannot be empty")
        self.ledger = ledger
        self._api_key = key.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = float(timeout_seconds)
        self.max_retries = max_retries
        self.opener = opener
        self.sleep = sleep
        self.clock = clock
        self.monotonic_clock = monotonic_clock
        self.provider_id = provider_id

    def _append(
        self, *, fixture_id: str, canonical_fixture_id: str | None,
        endpoint: str, started: datetime, received: datetime,
        append_started: datetime, elapsed: int | None,
        status: int | None, body: bytes | None, state: str,
        error_code: str | None, headers: Mapping[str, str], poll_id: str,
    ) -> None:
        self.ledger.append(
            provider_id=self.provider_id,
            provider_fixture_id=fixture_id,
            canonical_fixture_id=canonical_fixture_id,
            request_started_at_utc=started,
            response_received_at_utc=received,
            ledger_append_started_at_utc=append_started,
            source_endpoint=endpoint,
            http_status=status,
            raw_payload=body,
            result_state=state,
            provenance={"adapter": "api-football-fixture-poller-v1", "transport": "urllib"},
            error_code=error_code,
            poll_id=poll_id,
            transport_elapsed_ns=elapsed,
            response_headers=headers,
            collection_kind="prospective",
        )

    def poll_fixture(
        self, provider_fixture_id: str, *, canonical_fixture_id: str | None = None,
    ) -> FixturePollResult:
        if not isinstance(provider_fixture_id, str) or not provider_fixture_id.isdigit():
            raise ValueError("provider_fixture_id must be a positive numeric provider ID")
        if int(provider_fixture_id) <= 0:
            raise ValueError("provider_fixture_id must be positive")
        if canonical_fixture_id is not None and not canonical_fixture_id.strip():
            raise ValueError("canonical_fixture_id must be non-empty when supplied")

        query = urlencode({"id": provider_fixture_id})
        endpoint = f"{self.base_url}/fixtures?{query}"
        poll_ids: list[str] = []
        last_state = "poll_error"

        for attempt_index in range(self.max_retries + 1):
            request = Request(
                endpoint,
                headers={
                    "x-apisports-key": self._api_key,
                    "Accept": "application/json",
                    "User-Agent": "OMEGAPLUS-Hybrid-Engine/0.1",
                },
                method="GET",
            )
            started = self.clock()
            if not isinstance(started, datetime) or started.tzinfo is None or started.utcoffset() is None:
                raise ValueError("request clock must return timezone-aware timestamps")
            mono_start = self.monotonic_clock()
            if isinstance(mono_start, bool) or not isinstance(mono_start, int) or mono_start < 0:
                raise ValueError("monotonic clock must return a non-negative integer")
            response: _HttpAttempt | None = None
            transport_error: str | None = None
            try:
                with self.opener(request, timeout=self.timeout_seconds) as raw_response:
                    status = raw_response.status
                    headers = _safe_headers(getattr(raw_response, "headers", None))
                    try:
                        body = raw_response.read()
                    except Exception as exc:
                        transport_error = f"response_body_{type(exc).__name__}"
                        body = b""
                response = _HttpAttempt(status, body, headers)
            except HTTPError as exc:
                headers = _safe_headers(exc.headers)
                try:
                    body = exc.read()
                except Exception as read_exc:
                    transport_error = f"http_error_body_{type(read_exc).__name__}"
                    body = b""
                response = _HttpAttempt(exc.code, body, headers)
            except Exception as exc:
                transport_error = f"transport_{type(exc).__name__}"

            try:
                received = self.clock()
            except Exception:
                try:
                    mono_end = self.monotonic_clock()
                except Exception:
                    mono_end = None
                elapsed = (
                    mono_end - mono_start
                    if isinstance(mono_end, int) and not isinstance(mono_end, bool)
                    and mono_end >= mono_start else None
                )
                safe_status = (
                    response.status if response is not None
                    and isinstance(response.status, int)
                    and not isinstance(response.status, bool)
                    and 100 <= response.status <= 599 else None
                )
                safe_body = (
                    response.body if response is not None and isinstance(response.body, bytes)
                    else None
                )
                capture_poll_id = str(uuid.uuid4())
                self.ledger.append_capture_failure(
                    provider_id=self.provider_id,
                    provider_fixture_id=provider_fixture_id,
                    canonical_fixture_id=canonical_fixture_id,
                    request_started_at_utc=started,
                    response_received_at_utc=None,
                    ledger_append_started_at_utc=None,
                    source_endpoint=endpoint,
                    http_status=safe_status,
                    raw_payload=safe_body,
                    response_headers=response.headers if response is not None else {},
                    error_code="response_clock_unavailable",
                    transport_elapsed_ns=elapsed,
                    poll_id=capture_poll_id,
                )
                poll_ids.append(capture_poll_id)
                last_state = "poll_error"
                break

            try:
                mono_end = self.monotonic_clock()
            except Exception:
                mono_end = None
            try:
                append_started = self.clock()
            except Exception:
                elapsed = (
                    mono_end - mono_start
                    if isinstance(mono_end, int) and not isinstance(mono_end, bool)
                    and mono_end >= mono_start else None
                )
                safe_status = (
                    response.status if response is not None
                    and isinstance(response.status, int)
                    and not isinstance(response.status, bool)
                    and 100 <= response.status <= 599 else None
                )
                safe_body = (
                    response.body if response is not None and isinstance(response.body, bytes)
                    else None
                )
                capture_poll_id = str(uuid.uuid4())
                self.ledger.append_capture_failure(
                    provider_id=self.provider_id,
                    provider_fixture_id=provider_fixture_id,
                    canonical_fixture_id=canonical_fixture_id,
                    request_started_at_utc=started,
                    response_received_at_utc=received,
                    ledger_append_started_at_utc=None,
                    source_endpoint=endpoint,
                    http_status=safe_status,
                    raw_payload=safe_body,
                    response_headers=response.headers if response is not None else {},
                    error_code="append_clock_unavailable",
                    transport_elapsed_ns=elapsed,
                    poll_id=capture_poll_id,
                )
                poll_ids.append(capture_poll_id)
                last_state = "poll_error"
                break

            mono_valid = (
                isinstance(mono_end, int) and not isinstance(mono_end, bool)
                and mono_end >= mono_start
            )
            elapsed = mono_end - mono_start if mono_valid else None
            wall_valid = (
                isinstance(received, datetime) and received.tzinfo is not None and received.utcoffset() is not None
                and isinstance(append_started, datetime) and append_started.tzinfo is not None and append_started.utcoffset() is not None
                and started.astimezone(timezone.utc) <= received.astimezone(timezone.utc)
                <= append_started.astimezone(timezone.utc)
            )
            clock_error = None if mono_valid and wall_valid else (
                "monotonic_clock_anomaly" if not mono_valid else "wall_clock_order_anomaly"
            )
            poll_id = str(uuid.uuid4())
            poll_ids.append(poll_id)

            if transport_error is not None:
                error = clock_error or transport_error
                known_status = response.status if response is not None else None
                known_headers = response.headers if response is not None else {}
                self._append(
                    fixture_id=provider_fixture_id, canonical_fixture_id=canonical_fixture_id,
                    endpoint=endpoint, started=started, received=received,
                    append_started=append_started, elapsed=elapsed, status=known_status,
                    body=None, state="poll_error", error_code=error,
                    headers=known_headers, poll_id=poll_id,
                )
                last_state = "poll_error"
                if (
                    known_status in (429, 500, 502, 503, 504)
                    and attempt_index < self.max_retries
                ) or (known_status is None and attempt_index < self.max_retries):
                    self.sleep(min(2 ** attempt_index, 8))
                    continue
                break

            assert response is not None
            state = "poll_error"
            error = clock_error
            status_valid = (
                isinstance(response.status, int) and not isinstance(response.status, bool)
                and 100 <= response.status <= 599
            )
            if not status_valid:
                error = error or "invalid_http_status"
                response = _HttpAttempt(0, b"", {})
            elif not 200 <= response.status < 300:
                error = error or f"http_status_{response.status}"
            elif not response.body:
                error = error or "empty_success_payload"
            else:
                try:
                    state = _state_from_payload(response.body, provider_fixture_id)
                except ValueError as exc:
                    error = error or str(exc)
            if error is not None:
                state = "poll_error"

            self._append(
                fixture_id=provider_fixture_id, canonical_fixture_id=canonical_fixture_id,
                endpoint=endpoint, started=started, received=received,
                append_started=append_started, elapsed=elapsed,
                status=response.status if status_valid else None,
                body=response.body if status_valid else None,
                state=state, error_code=error,
                headers=response.headers, poll_id=poll_id,
            )
            last_state = state
            if status_valid and response.status in (429, 500, 502, 503, 504) and attempt_index < self.max_retries:
                self.sleep(min(2 ** attempt_index, 8))
                continue
            break

        return FixturePollResult(
            provider_fixture_id=provider_fixture_id,
            result_state=last_state,
            attempts=len(poll_ids),
            poll_ids=tuple(poll_ids),
        )
