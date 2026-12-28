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
