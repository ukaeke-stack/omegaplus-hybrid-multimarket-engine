"""Bind API-Football page responses to prospective fixture result observations.

The request-level transport ledger retains every retry. This adapter selects
only the final successful page response and binds its exact bytes and timestamps
to each validated fixture represented in that page.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from omegaplus_engine.data.api_football import ApiFootballClient, ApiFootballError
from omegaplus_engine.data.result_poll_ledger import ResultPollLedger
from omegaplus_engine.data.provider_transport_attempt_ledger import (
    ProviderTransportAttemptLedger,
)


_COMPLETED = {"FT", "AET", "PEN"}
_ABANDONED = {"ABD"}
_NOT_SETTLED = {
    "NS", "TBD", "1H", "HT", "2H", "ET", "BT", "P", "LIVE",
    "INT", "SUSP", "PST", "CANC",
}


class ApiFootballResultPollCapture:
    """Capture one validated fixture page into the prospective result ledger."""

    def __init__(
        self,
        client: ApiFootballClient,
        transport_ledger: ProviderTransportAttemptLedger,
        result_ledger: ResultPollLedger,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        if not isinstance(client, ApiFootballClient):
            raise TypeError("client must be an ApiFootballClient")
        if not isinstance(transport_ledger, ProviderTransportAttemptLedger):
            raise TypeError("transport_ledger must be a ProviderTransportAttemptLedger")
        if client.transport_attempt_ledger is not transport_ledger:
            raise ValueError("client must use the supplied transport_attempt_ledger")
        if not isinstance(result_ledger, ResultPollLedger):
            raise TypeError("result_ledger must be a ResultPollLedger")
        if not callable(clock):
            raise TypeError("clock must be callable")
        self.client = client
        self.transport_ledger = transport_ledger
        self.result_ledger = result_ledger
        self.clock = clock

    @staticmethod
    def _result_state(fixture: dict, index: int) -> str:
        fixture_data = fixture.get("fixture")
        if not isinstance(fixture_data, dict):
            raise ApiFootballError(
                f"API-Football fixture page has no valid fixture object at index {index}."
            )
        status_data = fixture_data.get("status")
        status = status_data.get("short") if isinstance(status_data, dict) else None
        if not isinstance(status, str) or not status.strip():
            return "unknown"
        normalized = status.strip().upper()
        if normalized in _COMPLETED:
            return "completed"
        if normalized in _ABANDONED:
            return "abandoned"
        if normalized in _NOT_SETTLED:
            return "not_settled"
        return "unknown"

    def fetch_and_record_page(
        self,
        date: str,
        *,
        page: int = 1,
        timezone_name: str = "Africa/Lagos",
        canonical_fixture_id: Callable[[str], str | None] | None = None,
    ) -> tuple[str, ...]:
        fixtures, _ = self.client.fetch_completed_fixtures_page(
            date, page=page, timezone_name=timezone_name
        )
        request_id = self.client.last_transport_request_id
        if not request_id:
            raise RuntimeError("API-Football request did not expose a transport request ID")
        attempts = self.transport_ledger.attempts(request_id)
        if not attempts:
            raise RuntimeError("API-Football request has no durable transport evidence")
        response = attempts[-1]
        if response["outcome"] != "http_response" or response["http_status"] != 200:
            if response["http_status"] == 204 and not fixtures:
                return ()
            raise RuntimeError("API-Football page is not bound to a successful HTTP response")
        if not isinstance(response["raw_payload"], bytes) or not response["raw_payload"]:
            raise RuntimeError("API-Football successful page has no exact response bytes")

        prepared: list[tuple[str, str, str | None]] = []
        seen_ids: set[str] = set()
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
            if isinstance(fixture_id, bool) or not isinstance(fixture_id, int) or fixture_id <= 0:
                raise ApiFootballError(
                    f"API-Football fixture page has an invalid fixture ID at index {index}."
                )
            provider_id = str(fixture_id)
            if provider_id in seen_ids:
                raise ApiFootballError("API-Football fixture page contains a duplicate fixture ID.")
            seen_ids.add(provider_id)
            canonical_id = (
                canonical_fixture_id(provider_id)
                if canonical_fixture_id is not None else None
            )
            if canonical_id is not None and (
                not isinstance(canonical_id, str) or not canonical_id.strip()
            ):
                raise ApiFootballError(
                    f"API-Football fixture page resolved an invalid canonical fixture ID at index {index}."
                )
            prepared.append((provider_id, self._result_state(fixture, index), canonical_id))

        observations: list[dict[str, object]] = []
        for provider_id, state, canonical_id in prepared:
            observations.append({
                "provider_id": "api-football",
                "provider_fixture_id": provider_id,
                "canonical_fixture_id": canonical_id,
                "request_started_at_utc": datetime.fromisoformat(response["request_started_at_utc"]),
                "response_received_at_utc": datetime.fromisoformat(response["response_received_at_utc"]),
                "ledger_recorded_at_utc": self.clock(),
                "source_endpoint": response["source_endpoint"],
                "http_status": response["http_status"],
                "raw_payload": response["raw_payload"],
                "result_state": state,
                "provenance": {
                    "authentication_mode": "api_key_header",
                    "authentication_header": "x-apisports-key",
                    "transport_evidence": "provider_transport_attempt_ledger",
                    "transport_request_id": request_id,
                    "transport_attempt_id": response["attempt_id"],
                    "payload_scope": "api_football_fixture_page",
                    "signature_status": "not_provided_by_adapter",
                    "publication_time_status": "not_observed",
                    "research_eligible": "false",
                },
                "collection_kind": "prospective",
            })
        return self.result_ledger.append_many(observations)
