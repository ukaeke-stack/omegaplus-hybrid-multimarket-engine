from datetime import datetime, timedelta, timezone
from email.message import Message
from urllib.error import HTTPError
from urllib.request import Request

import pytest

from omegaplus_engine.data.result_poll_ledger import ResultPollLedger
from omegaplus_engine.data.api_football_result_poller import (
    ApiFootballFixtureResultPoller,
    PROVIDER_ID,
)


BASE = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)


class FakeResponse:
    def __init__(self, status, body, headers=None):
        self.status = status
        self.body = body
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.body


def fixture_payload(fixture_id="123", status="FT"):
    return (
        b'{"response":[{"fixture":{"id":'
        + str(fixture_id).encode()
        + b',"status":{"short":"' + status.encode()
        + b'"}},"goals":{"home":1,"away":0}}]}'
    )


def clock_for(attempts=1):
    values = []
    for i in range(attempts):
        start = BASE + timedelta(seconds=i * 10)
        values.extend([start, start + timedelta(seconds=2), start + timedelta(seconds=3)])
    iterator = iter(values)
    return lambda: next(iterator)


def monotonic_for(attempts=1):
    iterator = iter([i for n in range(attempts) for i in (n * 1000, n * 1000 + 250)])
    return lambda: next(iterator)


def make_poller(tmp_path, responses, *, attempts=1, **kwargs):
    ledger = ResultPollLedger(tmp_path / "result-polls.sqlite")
    queue = list(responses)
    requests = []

    def opener(request, timeout):
        assert isinstance(request, Request)
        requests.append((request, timeout))
        item = queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    poller = ApiFootballFixtureResultPoller(
        ledger, api_key="test-secret", opener=opener, sleep=lambda _: None,
        clock=clock_for(attempts), monotonic_clock=monotonic_for(attempts),
        **kwargs,
    )
    return poller, ledger, requests


def test_completed_fixture_poll_preserves_raw_bytes_and_allowlisted_headers(tmp_path):
    raw = fixture_payload()
    response = FakeResponse(200, raw, {
        "content-type": "application/json",
        "x-request-id": "req-123",
        "x-apisports-key": "must-not-be-stored",
    })
    poller, ledger, requests = make_poller(tmp_path, [response])
    result = poller.poll_fixture("123", canonical_fixture_id="canonical-1")
    row = ledger.attempts(PROVIDER_ID, "123")[0]

    assert result.result_state == "completed"
    assert result.attempts == 1
    assert row["raw_payload"] == raw
    assert row["raw_payload_sha256"]
    assert row["response_headers_json"] == '{"content-type":"application/json","x-request-id":"req-123"}'
    assert row["canonical_fixture_id"] == "canonical-1"
    assert row["collection_kind"] == "prospective"
    assert row["schema_version"] == 3
    assert "test-secret" not in requests[0][0].full_url
    assert requests[0][0].get_header("X-apisports-key") == "test-secret"


@pytest.mark.parametrize(
    ("provider_status", "expected"),
    [("NS", "not_settled"), ("1H", "not_settled"), ("FT", "completed"),
     ("AET", "completed"), ("PEN", "completed"), ("PST", "postponed"),
     ("ABD", "abandoned"), ("CANC", "unknown"), ("MYSTERY", "unknown")],
)
def test_provider_status_mapping_is_conservative(tmp_path, provider_status, expected):
    poller, ledger, _ = make_poller(
        tmp_path, [FakeResponse(200, fixture_payload(status=provider_status))]
    )
    result = poller.poll_fixture("123")
    row = ledger.attempts(PROVIDER_ID, "123")[0]
    assert result.result_state == expected
    assert row["result_state"] == expected


def test_malformed_json_is_recorded_as_failed_attempt_not_unknown_result(tmp_path):
    raw = b"{not-json"
    poller, ledger, _ = make_poller(tmp_path, [FakeResponse(200, raw)])
    result = poller.poll_fixture("123")
    row = ledger.attempts(PROVIDER_ID, "123")[0]
    assert result.result_state == "poll_error"
    assert row["error_code"] == "invalid_json"
    assert row["raw_payload"] == raw


def test_fixture_identity_mismatch_is_quarantined(tmp_path):
    poller, ledger, _ = make_poller(
        tmp_path, [FakeResponse(200, fixture_payload(fixture_id="999"))]
    )
    result = poller.poll_fixture("123")
    row = ledger.attempts(PROVIDER_ID, "123")[0]
    assert result.result_state == "poll_error"
    assert row["error_code"] == "fixture_identity_mismatch"


def test_retryable_http_failure_and_success_are_two_distinct_attempts(tmp_path):
    poller, ledger, _ = make_poller(
        tmp_path,
        [FakeResponse(503, b"temporary"), FakeResponse(200, fixture_payload())],
        attempts=2, max_retries=1,
    )
    result = poller.poll_fixture("123")
    rows = ledger.attempts(PROVIDER_ID, "123")
    assert result.result_state == "completed"
    assert result.attempts == 2
    assert len({row["poll_id"] for row in rows}) == 2
    assert [row["result_state"] for row in rows] == ["poll_error", "completed"]
    assert rows[0]["http_status"] == 503
    assert rows[0]["raw_payload"] == b"temporary"


def test_network_timeout_is_recorded_and_retried_without_payload(tmp_path):
    poller, ledger, _ = make_poller(
        tmp_path, [TimeoutError(), FakeResponse(200, fixture_payload())],
        attempts=2, max_retries=1,
    )
    result = poller.poll_fixture("123")
    rows = ledger.attempts(PROVIDER_ID, "123")
    assert result.result_state == "completed"
    assert [row["error_code"] for row in rows] == ["transport_TimeoutError", None]
    assert rows[0]["raw_payload"] is None
    assert rows[0]["http_status"] is None


def test_non_retryable_http_failure_is_not_treated_as_result(tmp_path):
    poller, ledger, _ = make_poller(
        tmp_path, [FakeResponse(403, b"forbidden")], max_retries=3,
    )
    result = poller.poll_fixture("123")
    row = ledger.attempts(PROVIDER_ID, "123")[0]
    assert result.result_state == "poll_error"
    assert result.attempts == 1
    assert row["error_code"] == "http_status_403"


def test_invalid_fixture_id_is_rejected_before_transport(tmp_path):
    poller, ledger, requests = make_poller(tmp_path, [])
    with pytest.raises(ValueError, match="numeric"):
        poller.poll_fixture("../123")
    assert requests == []
    assert ledger.attempts(PROVIDER_ID, "123") == ()


def test_result_poll_ledger_restart_preserves_prospective_attempt(tmp_path):
    poller, ledger, _ = make_poller(tmp_path, [FakeResponse(200, fixture_payload())])
    poller.poll_fixture("123")
    reopened = ResultPollLedger(tmp_path / "result-polls.sqlite")
    assert reopened.attempts(PROVIDER_ID, "123")[0]["result_state"] == "completed"


def test_each_poll_is_a_new_attempt_not_historical_backfill(tmp_path):
    poller, ledger, _ = make_poller(
        tmp_path, [FakeResponse(200, fixture_payload()), FakeResponse(200, fixture_payload())],
        attempts=2,
    )
    poller.poll_fixture("123")
    poller.poll_fixture("123")
    rows = ledger.attempts(PROVIDER_ID, "123")
    assert len(rows) == 2
    assert all(row["collection_kind"] == "prospective" for row in rows)


def test_malformed_http_status_is_failed_without_untrusted_body(tmp_path):
    poller, ledger, _ = make_poller(
        tmp_path, [FakeResponse("200", fixture_payload())]
    )
    result = poller.poll_fixture("123")
    row = ledger.attempts(PROVIDER_ID, "123")[0]
    assert result.result_state == "poll_error"
    assert row["error_code"] == "invalid_http_status"
    assert row["http_status"] is None
    assert row["raw_payload"] is None


def test_response_header_allowlist_rejects_line_breaks(tmp_path):
    ledger = ResultPollLedger(tmp_path / "result-polls.sqlite")
    with pytest.raises(ValueError, match="single-line"):
        ledger.append(
            provider_id=PROVIDER_ID, provider_fixture_id="123",
            canonical_fixture_id=None,
            request_started_at_utc=BASE,
            response_received_at_utc=BASE + timedelta(seconds=1),
            ledger_append_started_at_utc=BASE + timedelta(seconds=2),
            source_endpoint="https://v3.football.api-sports.io/fixtures?id=123",
            http_status=200, raw_payload=b"{}", result_state="unknown",
            provenance={"adapter": "test"},
            response_headers={"etag": "bad\r\nheader"},
        )


class BrokenReadResponse(FakeResponse):
    def read(self):
        raise OSError("response stream interrupted")


class BrokenBody:
    def read(self):
        raise OSError("error body stream interrupted")


def test_success_response_body_read_failure_is_preserved_without_payload(tmp_path):
    poller, ledger, _ = make_poller(
        tmp_path, [BrokenReadResponse(200, b"ignored", {"content-type": "application/json"})]
    )
    result = poller.poll_fixture("123")
    row = ledger.attempts(PROVIDER_ID, "123")[0]
    assert result.result_state == "poll_error"
    assert row["error_code"] == "response_body_OSError"
    assert row["http_status"] == 200
    assert row["raw_payload"] is None
    assert row["response_headers_json"] == '{"content-type":"application/json"}'


def test_http_error_body_read_failure_preserves_status_without_payload(tmp_path):
    headers = {"content-type": "application/json", "x-request-id": "req-503"}
    error = HTTPError(
        "https://v3.football.api-sports.io/fixtures?id=123",
        503, "service unavailable", headers, BrokenBody(),
    )
    poller, ledger, _ = make_poller(
        tmp_path, [error], max_retries=0,
    )
    result = poller.poll_fixture("123")
    row = ledger.attempts(PROVIDER_ID, "123")[0]
    assert result.result_state == "poll_error"
    assert row["error_code"] == "http_error_body_OSError"
    assert row["http_status"] == 503
    assert row["raw_payload"] is None
    assert row["response_headers_json"] == '{"content-type":"application/json","x-request-id":"req-503"}'


@pytest.mark.parametrize(
    "base_url",
    [
        "http://v3.football.api-sports.io",
        "https://evil.example",
        "https://user:pass@v3.football.api-sports.io",
        "https://v3.football.api-sports.io/other",
        "https://v3.football.api-sports.io?next=evil",
        "https://v3.football.api-sports.io#fragment",
        "https://v3.football.api-sports.io:444",
    ],
)
def test_poller_rejects_unapproved_base_url_before_transport(tmp_path, base_url):
    ledger = ResultPollLedger(tmp_path / "result-polls.sqlite")
    with pytest.raises(ValueError, match="official API-Football"):
        ApiFootballFixtureResultPoller(
            ledger, api_key="test-secret", base_url=base_url,
            opener=lambda *_args, **_kwargs: pytest.fail("transport must not run"),
        )



def _clock_raising_on(call_number):
    calls = {"n": 0}
    def clock():
        calls["n"] += 1
        if calls["n"] == call_number:
            raise OSError("wall clock unavailable")
        return BASE + timedelta(seconds=calls["n"])
    return clock


def test_response_clock_failure_preserves_raw_response_as_failed_capture(tmp_path):
    ledger = ResultPollLedger(tmp_path / "result-polls.sqlite")
    response = FakeResponse(200, fixture_payload(), {"content-type": "application/json"})
    poller = ApiFootballFixtureResultPoller(
        ledger, api_key="test-secret", opener=lambda *_a, **_k: response,
        clock=_clock_raising_on(2), monotonic_clock=monotonic_for(1),
    )
    result = poller.poll_fixture("123")
    failures = ledger.capture_failures(PROVIDER_ID, "123")
    assert result.result_state == "poll_error"
    assert len(failures) == 1
    assert failures[0]["error_code"] == "response_clock_unavailable"
    assert failures[0]["request_started_at_utc"] is not None
    assert failures[0]["response_received_at_utc"] is None
    assert failures[0]["ledger_append_started_at_utc"] is None
    assert failures[0]["http_status"] == 200
    assert failures[0]["raw_payload"] == fixture_payload()
    assert result.attempts == 1
    assert result.poll_ids == (failures[0]["poll_id"],)


def test_append_clock_failure_preserves_response_time_but_not_append_time(tmp_path):
    ledger = ResultPollLedger(tmp_path / "result-polls.sqlite")
    response = FakeResponse(200, fixture_payload(), {"etag": "etag-1"})
    poller = ApiFootballFixtureResultPoller(
        ledger, api_key="test-secret", opener=lambda *_a, **_k: response,
        clock=_clock_raising_on(3), monotonic_clock=monotonic_for(1),
    )
    result = poller.poll_fixture("123")
    failures = ledger.capture_failures(PROVIDER_ID, "123")
    assert result.result_state == "poll_error"
    assert len(failures) == 1
    assert failures[0]["error_code"] == "append_clock_unavailable"
    assert failures[0]["response_received_at_utc"] is not None
    assert failures[0]["ledger_append_started_at_utc"] is None
    assert failures[0]["raw_payload"] == fixture_payload()
    assert result.attempts == 1
    assert result.poll_ids == (failures[0]["poll_id"],)


def test_request_clock_failure_prevents_transport_and_records_nothing(tmp_path):
    ledger = ResultPollLedger(tmp_path / "result-polls.sqlite")
    calls = []
    def broken_clock():
        calls.append("clock")
        raise OSError("clock unavailable")
    poller = ApiFootballFixtureResultPoller(
        ledger, api_key="test-secret",
        opener=lambda *_a, **_k: calls.append("transport"),
        clock=broken_clock,
    )
    with pytest.raises(OSError, match="clock unavailable"):
        poller.poll_fixture("123")
    assert calls == ["clock"]
    assert ledger.attempts(PROVIDER_ID, "123") == ()
    assert ledger.capture_failures(PROVIDER_ID, "123") == ()


def test_clock_capture_failure_is_excluded_from_availability_interval(tmp_path):
    ledger = ResultPollLedger(tmp_path / "result-polls.sqlite")
    ledger.append(
        provider_id=PROVIDER_ID, provider_fixture_id="123",
        canonical_fixture_id=None,
        request_started_at_utc=BASE,
        response_received_at_utc=BASE + timedelta(seconds=1),
        ledger_append_started_at_utc=BASE + timedelta(seconds=2),
        source_endpoint="https://v3.football.api-sports.io/fixtures?id=123",
        http_status=200, raw_payload=fixture_payload(status="NS"),
        result_state="not_settled", provenance={"test": "true"},
    )
    ledger.append_capture_failure(
        provider_id=PROVIDER_ID, provider_fixture_id="123",
        canonical_fixture_id=None, request_started_at_utc=BASE + timedelta(minutes=1),
        response_received_at_utc=None, ledger_append_started_at_utc=None,
        source_endpoint="https://v3.football.api-sports.io/fixtures?id=123",
        http_status=200, raw_payload=fixture_payload(status="FT"),
        response_headers={}, error_code="response_clock_unavailable",
    )
    interval = ledger.availability_interval(PROVIDER_ID, "123")
    assert interval.last_not_settled_at_utc is not None
    assert interval.first_completed_at_utc is None



def test_capture_failure_survives_restart_and_is_append_only(tmp_path):
    database = tmp_path / "result-polls.sqlite"
    ledger = ResultPollLedger(database)
    identifier = ledger.append_capture_failure(
        provider_id=PROVIDER_ID, provider_fixture_id="123",
        canonical_fixture_id=None, request_started_at_utc=BASE,
        response_received_at_utc=None, ledger_append_started_at_utc=None,
        source_endpoint="https://v3.football.api-sports.io/fixtures?id=123",
        http_status=200, raw_payload=fixture_payload(),
        response_headers={"content-type": "application/json"},
        error_code="response_clock_unavailable",
    )
    reopened = ResultPollLedger(database)
    rows = reopened.capture_failures(PROVIDER_ID, "123")
    assert len(rows) == 1
    assert rows[0]["poll_id"] == identifier
    assert rows[0]["raw_payload"] == fixture_payload()
    with reopened._connect() as db:
        with pytest.raises(Exception, match="append-only"):
            db.execute(
                "UPDATE result_poll_attempts SET error_code='changed' "
                "WHERE poll_id=? AND result_state='poll_error'",
                (identifier,),
            )
        with pytest.raises(Exception, match="append-only"):
            db.execute(
                "DELETE FROM result_poll_attempts WHERE poll_id=? AND result_state='poll_error'",
                (identifier,),
            )


def test_nullable_timestamp_migration_preserves_rows_indexes_and_triggers(tmp_path):
    import sqlite3

    database = tmp_path / "legacy-result-polls.sqlite"
    with sqlite3.connect(database) as db:
        db.executescript("""
            CREATE TABLE result_poll_attempts (
                poll_id TEXT PRIMARY KEY,
                schema_version INTEGER NOT NULL,
                provider_id TEXT NOT NULL,
                provider_fixture_id TEXT NOT NULL,
                canonical_fixture_id TEXT,
                request_started_at_utc TEXT NOT NULL,
                response_received_at_utc TEXT NOT NULL,
                ledger_append_started_at_utc TEXT NOT NULL,
                source_endpoint TEXT NOT NULL,
                http_status INTEGER,
                raw_payload_sha256 TEXT,
                raw_payload BLOB,
                result_state TEXT NOT NULL,
                provenance_json TEXT NOT NULL,
                collection_kind TEXT NOT NULL,
                error_code TEXT,
                transport_elapsed_ns INTEGER,
                response_headers_json TEXT NOT NULL DEFAULT '{}',
                UNIQUE(provider_id, provider_fixture_id, poll_id)
            );
            CREATE INDEX idx_result_poll_fixture_time
            ON result_poll_attempts(provider_id, provider_fixture_id, response_received_at_utc);
            CREATE TRIGGER result_poll_no_update
            BEFORE UPDATE ON result_poll_attempts BEGIN
                SELECT RAISE(ABORT, 'result poll attempts are append-only');
            END;
            CREATE TRIGGER result_poll_no_delete
            BEFORE DELETE ON result_poll_attempts BEGIN
                SELECT RAISE(ABORT, 'result poll attempts are append-only');
            END;
            INSERT INTO result_poll_attempts VALUES (
                'legacy-id', 2, 'provider', 'fixture', NULL,
                '2026-12-20T08:00:00+00:00',
                '2026-12-20T08:00:01+00:00',
                '2026-12-20T08:00:02+00:00',
                'https://example.com/results', 200, 'digest', X'7B7D',
                'completed', '{}', 'prospective', NULL, 10, '{}'
            );
        """)

    ledger = ResultPollLedger(database)
    with sqlite3.connect(database) as db:
        info = {row[1]: row for row in db.execute("PRAGMA table_info(result_poll_attempts)")}
        assert info["response_received_at_utc"][3] == 0
        assert info["ledger_append_started_at_utc"][3] == 0
        assert db.execute("SELECT poll_id, raw_payload FROM result_poll_attempts").fetchone() == (
            "legacy-id", b"{}"
        )
        assert db.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_result_poll_fixture_time'"
        ).fetchone() is not None
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE result_poll_attempts SET error_code='tampered' WHERE poll_id='legacy-id'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM result_poll_attempts WHERE poll_id='legacy-id'")

    new_id = ledger.append_capture_failure(
        provider_id="provider", provider_fixture_id="fixture",
        canonical_fixture_id=None,
        request_started_at_utc=BASE,
        response_received_at_utc=None,
        ledger_append_started_at_utc=None,
        source_endpoint="https://example.com/results",
        http_status=200, raw_payload=b'{"state":"FT"}',
        response_headers={}, error_code="response_clock_unavailable",
    )
    row = next(row for row in ledger.attempts("provider", "fixture") if row["poll_id"] == new_id)
    assert row["result_state"] == "poll_error"
    assert row["response_received_at_utc"] is None
    assert row["ledger_append_started_at_utc"] is None
