"""Capture API-Football result-page transport evidence without inventing signatures.

API-Football uses an API-key request header; this adapter records that
authentication mode and never labels the response as HMAC-signed.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from datetime import datetime, timezone
from threading import local
from typing import Callable
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from omegaplus_engine.data.api_football import ApiFootballClient, ApiFootballError
from omegaplus_engine.data.result_poll_ledger import ResultPollLedger


@dataclass(frozen=True, slots=True)
class CapturedHttpResponse:
    request_started_at_utc: datetime
    response_received_at_utc: datetime
    source_endpoint: str
    http_status: int
    raw_payload: bytes


class _CapturingResponse:
    def __init__(self, response, request_started_at_utc, endpoint, on_capture, clock):
        self._response = response
        self._started = request_started_at_utc
        self._endpoint = endpoint
        self._on_capture = on_capture
        self._clock = clock
        self.status = getattr(response, "status", 200)
        self.headers = getattr(response, "headers", None)

    def __enter__(self):
        enter = getattr(self._response, "__enter__", None)
        if enter:
            enter()
        return self

    def __exit__(self, exc_type, exc, tb):
        exit_method = getattr(self._response, "__exit__", None)
        if exit_method:
            return exit_method(exc_type, exc, tb)
        close = getattr(self._response, "close", None)
        if close:
            close()
        return False

    def read(self, *args, **kwargs):
        body = self._response.read(*args, **kwargs)
        if isinstance(body, bytes):
            self._on_capture(CapturedHttpResponse(
                request_started_at_utc=self._started,
                response_received_at_utc=self._clock(),
                source_endpoint=self._endpoint,
                http_status=self.status,
                raw_payload=body,
            ))
        return body


class ApiFootballResultPollCapture:
    """Fetch one page and append one transport-bound observation per fixture.

    The exact same page bytes are retained for each fixture represented in that
    response. This is page-level provenance, not a claim that the provider
    independently signed each fixture. Research eligibility remains false.
    """

    def __init__(
        self,
        ledger: ResultPollLedger,
        *,
        api_key: str | None = None,
        base_url: str = "https://v3.football.api-sports.io",
        timeout: float = 20.0,
        max_retries: int = 2,
        opener: Callable = urlopen,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ):
        self.ledger = ledger
        self.clock = clock
        # A client may be shared by concurrent collector tasks. Keep transport
        # evidence scoped to the calling thread so responses cannot cross-bind.
        self._capture_local = local()

        def capturing_opener(request: Request, *, timeout: float):
            started = self.clock()
            try:
                response = opener(request, timeout=timeout)
            except HTTPError as exc:
                # HTTPError is still a real HTTP response. Preserve its exact
                # body/status as transport evidence while leaving the exception
                # readable to ApiFootballClient's retry and status policy.
                body = exc.read()
                received = self.clock()
                if isinstance(body, bytes):
                    self._set_capture(CapturedHttpResponse(
                        request_started_at_utc=started,
                        response_received_at_utc=received,
                        source_endpoint=request.full_url,
                        http_status=exc.code,
                        raw_payload=body,
                    ))
                    exc.fp = BytesIO(body)
                raise
            return _CapturingResponse(
                response, started, request.full_url, self._set_capture, self.clock
            )

        self.client = ApiFootballClient(
            api_key, base_url=base_url, timeout=timeout,
            max_retries=max_retries, opener=capturing_opener,
        )

    def _set_capture(self, capture: CapturedHttpResponse) -> None:
        attempts = getattr(self._capture_local, "captures", None)
        if attempts is None:
            attempts = []
            self._capture_local.captures = attempts
        attempts.append(capture)

    @property
    def last_transport_captures(self) -> tuple[CapturedHttpResponse, ...]:
        """Return every HTTP response attempt observed by this calling thread.

        Includes retryable and final non-2xx HTTPError responses, but excludes
        connection failures that produced no HTTP response. This is diagnostic
        evidence only; failed date/page requests are not assigned to fixtures.
        """
        return tuple(getattr(self._capture_local, "captures", ()))

    @property
    def last_transport_capture(self) -> CapturedHttpResponse | None:
        """Return the final HTTP response attempt, if one was received."""
        attempts = self.last_transport_captures
        return attempts[-1] if attempts else None

    def fetch_and_record_page(
        self,
        date: str,
        *,
        page: int = 1,
        timezone_name: str = "Africa/Lagos",
        canonical_fixture_id: Callable[[str], str | None] | None = None,
    ) -> tuple[str, ...]:
        self._capture_local.captures = []
        fixtures, _ = self.client.fetch_completed_fixtures_page(
            date, page=page, timezone_name=timezone_name
        )
        capture = self.last_transport_capture
        if capture is None:
            raise RuntimeError("API-Football response was not captured at the transport boundary")

        # Validate the complete page before writing any fixture rows. Silently
        # skipping malformed entries would turn a partial page into an apparently
        # successful evidence capture and could hide provider schema drift.
        prepared: list[tuple[str, str, str | None]] = []
        seen_fixture_ids: set[str] = set()
        for index, fixture in enumerate(fixtures):
            if not isinstance(fixture, dict):
                raise ApiFootballError(
                    f"API-Football fixture page contains a malformed entry at index {index}."
                )
            fixture_data = fixture.get("fixture")
            if not isinstance(fixture_data, dict):
                raise ApiFootballError(
                    f"API-Football fixture page has no valid fixture object at index {index}."
                )
            fixture_id = fixture_data.get("id")
            if (
                isinstance(fixture_id, bool)
                or not isinstance(fixture_id, int)
                or fixture_id <= 0
            ):
                raise ApiFootballError(
                    f"API-Football fixture page has an invalid fixture ID at index {index}."
                )
            provider_fixture_id = str(fixture_id)
            if provider_fixture_id in seen_fixture_ids:
                raise ApiFootballError(
                    "API-Football fixture page contains a duplicate fixture ID."
                )
            seen_fixture_ids.add(provider_fixture_id)
            status_data = fixture_data.get("status")
            status = status_data.get("short") if isinstance(status_data, dict) else None
            if not isinstance(status, str) or not status.strip():
                state = "unknown"
            else:
                state = "completed" if status.strip() in {"FT", "AET", "PEN"} else "not_settled"
            canonical_id = (
                canonical_fixture_id(provider_fixture_id)
                if canonical_fixture_id is not None else None
            )
            if canonical_id is not None and (
                not isinstance(canonical_id, str) or not canonical_id.strip()
            ):
                raise ApiFootballError(
                    f"API-Football fixture page resolved an invalid canonical fixture ID at index {index}."
                )
            prepared.append((provider_fixture_id, state, canonical_id))

        recorded: list[str] = []
        for provider_fixture_id, state, canonical_id in prepared:
            recorded.append(self.ledger.append(
                provider_id="api-football",
                provider_fixture_id=provider_fixture_id,
                canonical_fixture_id=canonical_id,
                request_started_at_utc=capture.request_started_at_utc,
                response_received_at_utc=capture.response_received_at_utc,
                ledger_append_started_at_utc=self.clock(),
                source_endpoint=capture.source_endpoint,
                http_status=capture.http_status,
                raw_payload=capture.raw_payload,
                result_state=state,
                provenance={
                    "authentication_mode": "api_key_header",
                    "authentication_header": "x-apisports-key",
                    "transport_evidence": "captured_http_response",
                    "payload_scope": "api_football_fixture_page",
                    "signature_status": "not_provided_by_adapter",
                },
                collection_kind="prospective",
            ))
        return tuple(recorded)
