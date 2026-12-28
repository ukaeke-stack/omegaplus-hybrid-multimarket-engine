from datetime import datetime, timedelta, timezone
from email.message import Message
from urllib.request import Request

from omegaplus_engine.data.result_poll_ledger import ResultPollLedger
from omegaplus_engine.data.api_football import ApiFootballError
from omegaplus_engine.data.api_football_poll_capture import ApiFootballResultPollCapture


BASE = datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc)
BODY = b'{"errors":[],"response":[{"fixture":{"id":123,"status":{"short":"FT"}}},{"fixture":{"id":124,"status":{"short":"NS"}}}],"paging":{"current":1,"total":1}}'


class FakeResponse:
    status = 200
    headers = Message()

    def __init__(self, body):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._body


def test_api_football_page_is_captured_and_each_fixture_is_bound_to_exact_bytes(tmp_path):
    ticks = iter([BASE, BASE + timedelta(seconds=4), BASE + timedelta(seconds=5),
                  BASE + timedelta(seconds=6)])
    clock = lambda: next(ticks)
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")

    def opener(request: Request, *, timeout: float):
        assert request.get_header("X-apisports-key") == "test-key"
        return FakeResponse(BODY)

    capture = ApiFootballResultPollCapture(
        ledger, api_key="test-key", opener=opener, clock=clock
    )
    ids = capture.fetch_and_record_page("2026-12-28")
    assert len(ids) == 2

    completed = ledger.attempts("api-football", "123")[0]
    upcoming = ledger.attempts("api-football", "124")[0]
    assert completed["raw_payload"] == BODY
    assert upcoming["raw_payload"] == BODY
    assert completed["raw_payload_sha256"] == upcoming["raw_payload_sha256"]
    assert completed["result_state"] == "completed"
    assert upcoming["result_state"] == "not_settled"
    assert completed["request_started_at_utc"] == BASE.isoformat()
    assert completed["response_received_at_utc"] == (BASE + timedelta(seconds=4)).isoformat()
    assert '"test-key"' not in completed["provenance_json"]
    assert "hmac" not in completed["provenance_json"].lower()


def test_invalid_fixture_id_rejects_entire_page_without_partial_ledger_writes(tmp_path):
    body = b'{"errors":[],"response":[{"fixture":{"id":123,"status":{"short":"FT"}}},{"fixture":{"id":false,"status":{"short":"FT"}}}],"paging":{"current":1,"total":1}}'
    ticks = iter([BASE, BASE + timedelta(seconds=1)])
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    capture = ApiFootballResultPollCapture(
        ledger,
        api_key="test-key",
        opener=lambda request, timeout: FakeResponse(body),
        clock=lambda: next(ticks),
    )
    try:
        capture.fetch_and_record_page("2026-12-28")
    except ApiFootballError as exc:
        assert "invalid fixture ID" in str(exc)
    else:
        raise AssertionError("malformed fixture ID must reject the complete page")
    assert ledger.attempts("api-football", "123") == ()


def test_duplicate_fixture_ids_reject_entire_page_without_partial_ledger_writes(tmp_path):
    body = b'{"errors":[],"response":[{"fixture":{"id":123,"status":{"short":"FT"}}},{"fixture":{"id":123,"status":{"short":"AET"}}}],"paging":{"current":1,"total":1}}'
    ticks = iter([BASE, BASE + timedelta(seconds=1)])
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    capture = ApiFootballResultPollCapture(
        ledger,
        api_key="test-key",
        opener=lambda request, timeout: FakeResponse(body),
        clock=lambda: next(ticks),
    )
    try:
        capture.fetch_and_record_page("2026-12-28")
    except ApiFootballError as exc:
        assert "duplicate fixture ID" in str(exc)
    else:
        raise AssertionError("duplicate fixture IDs must reject the complete page")
    assert ledger.attempts("api-football", "123") == ()



def test_invalid_later_canonical_mapping_rejects_page_before_any_ledger_writes(tmp_path):
    body = BODY
    ticks = iter([BASE, BASE + timedelta(seconds=1)])
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    capture = ApiFootballResultPollCapture(
        ledger,
        api_key="test-key",
        opener=lambda request, timeout: FakeResponse(body),
        clock=lambda: next(ticks),
    )

    def resolve(provider_fixture_id):
        return "canonical:123" if provider_fixture_id == "123" else ""

    try:
        capture.fetch_and_record_page(
            "2026-12-28", canonical_fixture_id=resolve
        )
    except ApiFootballError as exc:
        assert "invalid canonical fixture ID" in str(exc)
    else:
        raise AssertionError("invalid canonical mapping must reject the complete page")
    assert ledger.attempts("api-football", "123") == ()
    assert ledger.attempts("api-football", "124") == ()


def test_shared_capture_adapter_keeps_concurrent_response_evidence_thread_local(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    import json

    barrier = Barrier(2)
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")

    def opener(request, timeout):
        from urllib.parse import parse_qs, urlparse
        requested_date = parse_qs(urlparse(request.full_url).query)["date"][0]
        fixture_id = 123 if requested_date == "2026-12-28" else 124
        body = json.dumps({
            "errors": [],
            "response": [{"fixture": {"id": fixture_id, "status": {"short": "FT"}}}],
            "paging": {"current": 1, "total": 1},
        }).encode()
        barrier.wait(timeout=5)
        return FakeResponse(body)

    capture = ApiFootballResultPollCapture(
        ledger, api_key="test-key", opener=opener
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(capture.fetch_and_record_page, "2026-12-28"),
            pool.submit(capture.fetch_and_record_page, "2026-12-29"),
        ]
        results = [future.result(timeout=10) for future in futures]

    assert all(len(result) == 1 for result in results)
    first = ledger.attempts("api-football", "123")
    second = ledger.attempts("api-football", "124")
    assert len(first) == len(second) == 1
    assert b'"id": 123' in first[0]["raw_payload"]
    assert b'"id": 124' in second[0]["raw_payload"]


def test_failed_http_response_is_captured_after_retries_without_fixture_attribution(tmp_path):
    from io import BytesIO
    from urllib.error import HTTPError

    ticks = iter([
        BASE, BASE + timedelta(seconds=1),
        BASE + timedelta(seconds=2), BASE + timedelta(seconds=3),
    ])
    calls = []

    def opener(request, timeout):
        calls.append(request.full_url)
        raise HTTPError(
            request.full_url, 503, "service unavailable", Message(),
            BytesIO(b'{"error":"temporary outage"}'),
        )

    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    capture = ApiFootballResultPollCapture(
        ledger, api_key="test-key", opener=opener,
        max_retries=1, clock=lambda: next(ticks),
    )
    try:
        capture.fetch_and_record_page("2026-12-28")
    except ApiFootballError as exc:
        assert "HTTP 503" in str(exc)
    else:
        raise AssertionError("final HTTP 503 must remain a provider error")

    evidence = capture.last_transport_capture
    attempts = capture.last_transport_captures
    assert len(calls) == 2
    assert len(attempts) == 2
    assert [attempt.http_status for attempt in attempts] == [503, 503]
    assert all(attempt.raw_payload == b'{"error":"temporary outage"}' for attempt in attempts)
    assert evidence is attempts[-1]
    assert evidence.request_started_at_utc == BASE + timedelta(seconds=2)
    assert evidence.response_received_at_utc == BASE + timedelta(seconds=3)
    # The failed date-level request cannot be attributed to any fixture ID.
    assert ledger.attempts("api-football", "123") == ()
