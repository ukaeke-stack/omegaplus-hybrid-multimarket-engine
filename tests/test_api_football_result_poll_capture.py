from datetime import datetime, timedelta, timezone
from email.message import Message
from io import BytesIO
from urllib.error import HTTPError
import json

import pytest

from omegaplus_engine.data.api_football import ApiFootballClient, ApiFootballError
from omegaplus_engine.data.api_football_result_poll_capture import ApiFootballResultPollCapture
from omegaplus_engine.data.provider_transport_attempt_ledger import ProviderTransportAttemptLedger
from omegaplus_engine.data.result_poll_ledger import ResultPollLedger


BASE = datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc)


class FakeResponse:
    status = 200
    headers = {}

    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.body


def make_capture(tmp_path, body, *, clock_values=None, opener=None, retries=0):
    ticks = iter(clock_values or [
        BASE, BASE + timedelta(seconds=1), BASE + timedelta(seconds=2),
        BASE + timedelta(seconds=3), BASE + timedelta(seconds=4),
    ])
    transport = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    results = ResultPollLedger(tmp_path / "results.sqlite")
    client = ApiFootballClient(
        "test-api-key",
        opener=opener or (lambda request, timeout: FakeResponse(body)),
        max_retries=retries,
        sleep=lambda _: None,
        transport_attempt_ledger=transport,
        transport_clock=lambda: next(ticks),
    )
    return ApiFootballResultPollCapture(
        client, transport, results,
        clock=lambda: next(ticks),
    ), transport, results


def body_for(fixtures):
    return json.dumps({
        "errors": [],
        "response": fixtures,
        "paging": {"current": 1, "total": 1},
    }).encode()


def fixture(fixture_id, status):
    return {"fixture": {"id": fixture_id, "status": {"short": status}}}


def test_successful_page_binds_exact_transport_bytes_to_each_fixture(tmp_path):
    raw = body_for([fixture(123, "FT"), fixture(124, "NS")])
    capture, transport, results = make_capture(tmp_path, raw)
    ids = capture.fetch_and_record_page("2026-12-28")
    assert len(ids) == 2
    first = results.attempts("api-football", "123")[0]
    second = results.attempts("api-football", "124")[0]
    assert first["raw_payload"] == second["raw_payload"] == raw
    assert first["raw_payload_sha256"] == second["raw_payload_sha256"]
    assert first["result_state"] == "completed"
    assert second["result_state"] == "not_settled"
    assert first["source_endpoint"] == "https://v3.football.api-sports.io/fixtures"
    assert first["response_received_at_utc"] == (BASE + timedelta(seconds=1)).isoformat()
    assert '"test-api-key"' not in first["provenance_json"]
    assert "not_provided_by_adapter" in first["provenance_json"]
    assert '"research_eligible":"false"' in first["provenance_json"]
    assert '"publication_time_status":"not_observed"' in first["provenance_json"]
    request_id = capture.client.last_transport_request_id
    assert len(transport.attempts(request_id)) == 1


def test_page_retry_uses_final_success_response_not_failed_retry_payload(tmp_path):
    raw = body_for([fixture(123, "FT")])
    ticks = iter([
        BASE, BASE + timedelta(seconds=1), BASE + timedelta(seconds=2),
        BASE + timedelta(seconds=3), BASE + timedelta(seconds=4),
        BASE + timedelta(seconds=5), BASE + timedelta(seconds=6),
        BASE + timedelta(seconds=7),
    ])
    calls = []

    def opener(request, timeout):
        calls.append(request)
        if len(calls) == 1:
            raise HTTPError(
                request.full_url, 503, "retry", Message(), BytesIO(b'{"error":"busy"}')
            )
        return FakeResponse(raw)

    transport = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    results = ResultPollLedger(tmp_path / "results.sqlite")
    client = ApiFootballClient(
        "test-api-key", opener=opener, max_retries=1, sleep=lambda _: None,
        transport_attempt_ledger=transport, transport_clock=lambda: next(ticks),
    )
    capture = ApiFootballResultPollCapture(
        client, transport, results, clock=lambda: next(ticks)
    )
    capture.fetch_and_record_page("2026-12-28")
    attempts = transport.attempts(client.last_transport_request_id)
    assert [row["http_status"] for row in attempts] == [503, 200]
    result = results.attempts("api-football", "123")[0]
    assert result["raw_payload"] == raw
    assert result["request_started_at_utc"] == attempts[-1]["request_started_at_utc"]
    assert result["response_received_at_utc"] == attempts[-1]["response_received_at_utc"]


@pytest.mark.parametrize(
    "fixtures, expected",
    [
        ([fixture(123, "FT"), fixture(False, "FT")], "invalid fixture ID"),
        ([fixture(123, "FT"), fixture(123, "NS")], "duplicate fixture ID"),
        ([fixture(123, "FT"), "malformed"], "malformed fixture entry"),
    ],
)
def test_invalid_page_is_rejected_before_any_fixture_result_rows(tmp_path, fixtures, expected):
    capture, _, results = make_capture(tmp_path, body_for(fixtures))
    with pytest.raises(ApiFootballError, match=expected):
        capture.fetch_and_record_page("2026-12-28")
    assert results.attempts("api-football", "123") == ()


def test_invalid_later_canonical_binding_rejects_page_before_writes(tmp_path):
    raw = body_for([fixture(123, "FT"), fixture(124, "NS")])
    capture, _, results = make_capture(tmp_path, raw)

    def resolve(provider_id):
        return "canonical:123" if provider_id == "123" else ""

    with pytest.raises(ApiFootballError, match="invalid canonical fixture ID"):
        capture.fetch_and_record_page("2026-12-28", canonical_fixture_id=resolve)
    assert results.attempts("api-football", "123") == ()
    assert results.attempts("api-football", "124") == ()


def test_empty_204_page_has_transport_evidence_but_no_fixture_rows(tmp_path):
    ticks = iter([BASE, BASE + timedelta(seconds=1), BASE + timedelta(seconds=2)])
    transport = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    results = ResultPollLedger(tmp_path / "results.sqlite")

    class NoContent(FakeResponse):
        status = 204

    client = ApiFootballClient(
        "test-api-key", opener=lambda request, timeout: NoContent(b""),
        transport_attempt_ledger=transport, transport_clock=lambda: next(ticks),
    )
    capture = ApiFootballResultPollCapture(client, transport, results)
    assert capture.fetch_and_record_page("2026-12-28") == ()
    assert len(transport.attempts(client.last_transport_request_id)) == 1
    assert results.attempts("api-football", "123") == ()


def test_capture_requires_shared_transport_ledger(tmp_path):
    transport = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    other = ProviderTransportAttemptLedger(tmp_path / "other.sqlite")
    results = ResultPollLedger(tmp_path / "results.sqlite")
    client = ApiFootballClient("test-api-key", transport_attempt_ledger=transport)
    with pytest.raises(ValueError, match="supplied transport_attempt_ledger"):
        ApiFootballResultPollCapture(client, other, results)


def test_shared_capture_isolates_concurrent_page_request_evidence(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from urllib.parse import parse_qs, urlsplit

    barrier = Barrier(2)
    transport = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    results = ResultPollLedger(tmp_path / "results.sqlite")

    def opener(request, timeout):
        requested_date = parse_qs(urlsplit(request.full_url).query)["date"][0]
        fixture_id = 123 if requested_date == "2026-12-28" else 124
        raw = body_for([fixture(fixture_id, "FT")])
        barrier.wait(timeout=5)
        return FakeResponse(raw)

    client = ApiFootballClient(
        "test-api-key", opener=opener, transport_attempt_ledger=transport
    )
    capture = ApiFootballResultPollCapture(client, transport, results)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(capture.fetch_and_record_page, "2026-12-28"),
            pool.submit(capture.fetch_and_record_page, "2026-12-29"),
        ]
        results_by_call = [future.result(timeout=10) for future in futures]

    assert all(len(ids) == 1 for ids in results_by_call)
    first = results.attempts("api-football", "123")
    second = results.attempts("api-football", "124")
    assert len(first) == len(second) == 1
    assert b'"id": 123' in first[0]["raw_payload"]
    assert b'"id": 124' in second[0]["raw_payload"]
    assert first[0]["provenance_json"] != second[0]["provenance_json"]


def test_capture_rejects_missing_transport_ledger(tmp_path):
    results = ResultPollLedger(tmp_path / "results.sqlite")
    client = ApiFootballClient("test-api-key")
    with pytest.raises(TypeError, match="transport_ledger"):
        ApiFootballResultPollCapture(client, None, results)
