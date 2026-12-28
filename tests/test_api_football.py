from datetime import datetime, timedelta, timezone
import json
import hashlib
from urllib.error import HTTPError
from io import BytesIO

import pytest

from omegaplus_engine.data.api_football import (
    ApiFootballClient,
    ApiFootballError,
    completed_fixture_to_match_record,
    import_completed_fixtures,
    fixture_to_record,
)
from omegaplus_engine.data.match_store import CanonicalMatchStore
from omegaplus_engine.data.provider_transport_attempt_ledger import ProviderTransportAttemptLedger


NOW = datetime(2026, 12, 18, 20, tzinfo=timezone.utc)


def fixture(status="FT", home=2, away=1, fixture_id=987):
    return {
        "fixture": {
            "id": fixture_id,
            "date": "2026-12-18T15:00:00+00:00",
            "status": {"short": status},
        },
        "league": {"name": "Example League"},
        "teams": {"home": {"name": "Home FC"}, "away": {"name": "Away FC"}},
        "goals": {"home": home, "away": away},
    }


class FakeResponse:
    status = 200

    def __init__(self, payload):
        self.payload = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


def test_requires_key_without_disclosing_it():
    with pytest.raises(ApiFootballError, match="APIFOOTBALL_KEY"):
        ApiFootballClient(api_key="")


def test_request_uses_provider_header_and_paginates():
    requests = []

    def opener(request, timeout):
        requests.append(request)
        page = int(request.full_url.split("page=")[1])
        return FakeResponse({
            "errors": [],
            "paging": {"current": page, "total": 2},
            "response": [fixture(fixture_id=page)],
        })

    client = ApiFootballClient("test-secret", opener=opener, sleep=lambda _: None)
    rows = client.fetch_completed_fixtures("2026-12-18")
    assert len(rows) == 2
    assert requests[0].get_header("X-apisports-key") == "test-secret"
    assert "page=2" in requests[1].full_url


def test_maps_completed_fixture_to_canonical_match():
    record = completed_fixture_to_match_record(fixture(), retrieved_at_utc=NOW)
    assert record.match_id == "api-football:987"
    assert record.kickoff_utc == datetime(2026, 12, 18, 15, tzinfo=timezone.utc)
    assert record.over_2_5 is True


def test_skips_live_fixture_and_null_score():
    assert completed_fixture_to_match_record(fixture(status="1H"), retrieved_at_utc=NOW) is None
    assert completed_fixture_to_match_record(fixture(home=None), retrieved_at_utc=NOW) is None


def test_rejects_naive_kickoff():
    bad = fixture()
    bad["fixture"]["date"] = "2026-12-18T15:00:00"
    with pytest.raises(ApiFootballError, match="timezone"):
        completed_fixture_to_match_record(bad, retrieved_at_utc=NOW)


def test_import_persists_completed_and_skips_live():
    class Client:
        def fetch_completed_fixtures(self, date, *, timezone_name="Africa/Lagos"):
            self.timezone_name = timezone_name
            return [fixture(), fixture(status="NS", fixture_id=988)]

    store = CanonicalMatchStore()
    try:
        counts = import_completed_fixtures(Client(), store, "2026-12-18", retrieved_at_utc=NOW)
        assert counts == {
            "provider_fixtures_received": 2,
            "completed_results_persisted_or_reused": 1,
            "non_final_or_unsettled_skipped": 1,
        }
        assert store.observation_count() == 1
    finally:
        store.close()


def test_retries_direct_timeout_then_succeeds():
    calls = []
    sleeps = []

    def opener(request, timeout):
        calls.append(request)
        if len(calls) == 1:
            raise TimeoutError("socket timed out")
        return FakeResponse({"errors": [], "response": [], "paging": {"total": 1}})

    client = ApiFootballClient(
        "test-key", opener=opener, sleep=sleeps.append, max_retries=1
    )
    assert client.fetch_completed_fixtures("2026-12-18") == []
    assert len(calls) == 2
    assert sleeps == [1]


def test_exhausted_direct_timeouts_are_sanitized():
    calls = []

    def opener(request, timeout):
        calls.append(request)
        raise TimeoutError("private socket diagnostic")

    client = ApiFootballClient(
        "private-test-key", opener=opener, sleep=lambda _: None, max_retries=1
    )
    with pytest.raises(ApiFootballError, match="Could not reach API-Football") as error:
        client.fetch_completed_fixtures("2026-12-18")
    assert len(calls) == 2
    assert "private socket diagnostic" not in str(error.value)
    assert "private-test-key" not in str(error.value)



def test_retries_connection_reset_then_succeeds():
    calls = []
    sleeps = []

    def opener(request, timeout):
        calls.append(request)
        if len(calls) == 1:
            raise ConnectionResetError("private connection reset detail")
        return FakeResponse({"errors": [], "response": [], "paging": {"total": 1}})

    client = ApiFootballClient(
        "test-key", opener=opener, sleep=sleeps.append, max_retries=1
    )
    assert client.fetch_completed_fixtures("2026-12-18") == []
    assert len(calls) == 2
    assert sleeps == [1]


def test_exhausted_connection_errors_are_sanitized():
    calls = []

    def opener(request, timeout):
        calls.append(request)
        raise ConnectionResetError("private connection reset detail")

    client = ApiFootballClient(
        "private-test-key", opener=opener, sleep=lambda _: None, max_retries=1
    )
    with pytest.raises(ApiFootballError, match="Could not reach API-Football") as error:
        client.fetch_completed_fixtures("2026-12-18")
    assert len(calls) == 2
    assert "private connection reset detail" not in str(error.value)
    assert "private-test-key" not in str(error.value)

def test_auth_failure_is_sanitized():
    def opener(request, timeout):
        raise HTTPError(request.full_url, 401, "Unauthorized", {}, BytesIO(b"secret"))

    client = ApiFootballClient("do-not-leak", opener=opener)
    with pytest.raises(ApiFootballError) as error:
        client.fetch_completed_fixtures("2026-12-18")
    assert "do-not-leak" not in str(error.value)


def test_quota_headers_are_exposed_without_raw_response_or_key():
    class QuotaResponse(FakeResponse):
        headers = {
            "x-ratelimit-requests-limit": "100",
            "x-ratelimit-requests-remaining": "87",
            "set-cookie": "must-not-be-exposed",
        }

    client = ApiFootballClient(
        "private-test-key",
        opener=lambda request, timeout: QuotaResponse({"errors": [], "response": [], "paging": {"total": 1}}),
    )
    client.fetch_completed_fixtures("2026-12-18")
    assert client.last_quota == {
        "x-ratelimit-requests-limit": "100",
        "x-ratelimit-requests-remaining": "87",
    }
    snapshot = client.last_quota
    snapshot["x-ratelimit-requests-remaining"] = "0"
    assert client.last_quota["x-ratelimit-requests-remaining"] == "87"


def test_retries_rate_limit_then_succeeds_with_bounded_retry_after():
    calls = []
    sleeps = []

    def opener(request, timeout):
        calls.append(request)
        if len(calls) == 1:
            raise HTTPError(
                request.full_url, 429, "Rate limited",
                {"Retry-After": "3"}, BytesIO(b""),
            )
        return FakeResponse({"errors": [], "response": [], "paging": {"total": 1}})

    client = ApiFootballClient(
        "test-key", opener=opener, sleep=sleeps.append, max_retries=2
    )
    assert client.fetch_completed_fixtures("2026-12-18") == []
    assert len(calls) == 2
    assert sleeps == [3.0]


def test_caps_retry_after_and_does_not_retry_authentication_failure():
    calls = []
    sleeps = []

    def opener(request, timeout):
        calls.append(request)
        raise HTTPError(
            request.full_url, 429, "Rate limited",
            {"Retry-After": "900"}, BytesIO(b""),
        )

    client = ApiFootballClient(
        "test-key", opener=opener, sleep=sleeps.append, max_retries=1
    )
    with pytest.raises(ApiFootballError, match="HTTP 429"):
        client.fetch_completed_fixtures("2026-12-18")
    assert len(calls) == 2
    assert sleeps == [30.0]


def test_provider_error_payload_is_not_echoed():
    secret_detail = "provider-private-diagnostic"
    client = ApiFootballClient(
        "test-key",
        opener=lambda request, timeout: FakeResponse({
            "errors": {"detail": secret_detail},
            "response": [],
        }),
    )
    with pytest.raises(ApiFootballError) as error:
        client.fetch_completed_fixtures("2026-12-18")
    assert secret_detail not in str(error.value)


def test_rejects_invalid_pagination_total():
    client = ApiFootballClient(
        "test-key",
        opener=lambda request, timeout: FakeResponse({
            "errors": [], "response": [], "paging": {"total": True},
        }),
    )
    with pytest.raises(ApiFootballError, match="pagination"):
        client.fetch_completed_fixtures("2026-12-18")


def test_rejects_non_object_provider_json():
    class RawResponse(FakeResponse):
        def read(self):
            return b"[]"

    client = ApiFootballClient(
        "test-key", opener=lambda request, timeout: RawResponse({})
    )
    with pytest.raises(ApiFootballError, match="response shape"):
        client.fetch_completed_fixtures("2026-12-18")


def test_results_import_records_immutable_run_and_quality_report():
    from omegaplus_engine.data.results_ingestion_ledger import ResultsIngestionRunLedger

    class Client:
        last_quota = {"x-ratelimit-requests-remaining": "80", "set-cookie": "ignored"}

        def fetch_completed_fixtures(self, date, *, timezone_name="Africa/Lagos"):
            return [fixture(), fixture(status="NS", fixture_id=988)]

    store = CanonicalMatchStore()
    ledger = ResultsIngestionRunLedger()
    try:
        result = import_completed_fixtures(
            Client(), store, "2026-12-18",
            retrieved_at_utc=NOW, run_ledger=ledger,
        )
        assert result["completed_results_new"] == 1
        assert result["completed_results_reused"] == 0
        assert result["quality_report"]["status"] == "clean"
        assert result["ingestion_run"]["timezone_name"] == "Africa/Lagos"
        assert result["quality_report"]["observation_count"] == 1
        assert result["ingestion_run"]["report"]["quality_scope"] == "all_persisted_observations"
        rows = ledger.recent()
        assert len(rows) == 1
        assert rows[0]["quota"] == {"x-ratelimit-requests-remaining": "80"}
    finally:
        ledger.close()
        store.close()


def test_repeated_results_import_reuses_observation_but_records_new_run():
    from omegaplus_engine.data.results_ingestion_ledger import ResultsIngestionRunLedger

    class Client:
        def fetch_completed_fixtures(self, date, *, timezone_name="Africa/Lagos"):
            return [fixture()]

    store = CanonicalMatchStore()
    ledger = ResultsIngestionRunLedger()
    try:
        first = import_completed_fixtures(
            Client(), store, "2026-12-18",
            retrieved_at_utc=NOW, run_ledger=ledger,
        )
        second = import_completed_fixtures(
            Client(), store, "2026-12-18",
            retrieved_at_utc=NOW, run_ledger=ledger,
        )
        assert first["completed_results_new"] == 1
        assert second["completed_results_reused"] == 1
        assert store.observation_count() == 1
        assert len(ledger.recent()) == 2
    finally:
        ledger.close()
        store.close()


def test_completed_results_import_passes_explicit_timezone_to_provider():
    class Client:
        def __init__(self):
            self.requested_timezone = None

        def fetch_completed_fixtures(self, date, *, timezone_name="Africa/Lagos"):
            self.requested_timezone = timezone_name
            return []

    client = Client()
    store = CanonicalMatchStore()
    try:
        result = import_completed_fixtures(
            client, store, "2026-12-18", timezone_name="Europe/London"
        )
        assert client.requested_timezone == "Europe/London"
        assert result["provider_fixtures_received"] == 0
    finally:
        store.close()


def test_completed_results_import_rejects_empty_timezone():
    class Client:
        def fetch_completed_fixtures(self, date, *, timezone_name="Africa/Lagos"):
            raise AssertionError("provider must not be called")

    store = CanonicalMatchStore()
    try:
        with pytest.raises(ValueError, match="timezone_name"):
            import_completed_fixtures(
                Client(), store, "2026-12-18", timezone_name=" "
            )
    finally:
        store.close()


def test_rejects_non_object_pagination_metadata():
    client = ApiFootballClient(
        "test-key",
        opener=lambda request, timeout: FakeResponse({
            "errors": [], "response": [], "paging": [],
        }),
    )
    with pytest.raises(ApiFootballError, match="pagination"):
        client.fetch_completed_fixtures("2026-12-18")


def test_rejects_pagination_current_page_mismatch():
    client = ApiFootballClient(
        "test-key",
        opener=lambda request, timeout: FakeResponse({
            "errors": [], "response": [],
            "paging": {"current": 2, "total": 2},
        }),
    )
    with pytest.raises(ApiFootballError, match="inconsistent pagination"):
        client.fetch_completed_fixtures("2026-12-18")


def test_rejects_malformed_fixture_entry_before_import():
    client = ApiFootballClient(
        "test-key",
        opener=lambda request, timeout: FakeResponse({
            "errors": [], "response": ["not-a-fixture"],
            "paging": {"current": 1, "total": 1},
        }),
    )
    with pytest.raises(ApiFootballError, match="malformed fixture entry"):
        client.fetch_completed_fixtures("2026-12-18")


@pytest.mark.parametrize("bad_status", [None, [], {}, 7])
def test_rejects_malformed_completed_result_status(bad_status):
    bad = fixture()
    bad["fixture"]["status"]["short"] = bad_status
    with pytest.raises(ApiFootballError, match="invalid status"):
        completed_fixture_to_match_record(bad, retrieved_at_utc=NOW)


@pytest.mark.parametrize("bad_retrieval_time", ["2026-12-18T20:00:00Z", 0, False])
def test_rejects_non_datetime_retrieval_timestamp(bad_retrieval_time):
    with pytest.raises(ValueError, match="must be a datetime"):
        completed_fixture_to_match_record(
            fixture(), retrieved_at_utc=bad_retrieval_time
        )



def test_fixture_to_record_normalizes_timestamps_and_metadata():
    record = fixture_to_record(fixture(status="NS"), retrieved_at_utc=NOW)
    assert record.fixture_id == "api-football:987"
    assert record.kickoff_utc == datetime(2026, 12, 18, 15, tzinfo=timezone.utc)
    assert record.retrieved_at_utc == NOW
    assert record.status == "NS"


@pytest.mark.parametrize("bad_retrieval_time", ["2026-12-18T20:00:00Z", 0, False, []])
def test_fixture_to_record_rejects_non_datetime_retrieval_time(bad_retrieval_time):
    with pytest.raises(ValueError, match="must be a datetime"):
        fixture_to_record(fixture(status="NS"), retrieved_at_utc=bad_retrieval_time)


def test_fixture_to_record_accepts_pre_kickoff_metadata_retrieval():
    before_kickoff = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    record = fixture_to_record(fixture(status="NS"), retrieved_at_utc=before_kickoff)
    assert record.retrieved_at_utc == before_kickoff
    assert record.retrieved_at_utc < record.kickoff_utc


@pytest.mark.parametrize("bad_status", [None, [], {}, 7, " "])
def test_fixture_to_record_rejects_malformed_status(bad_status):
    bad = fixture(status="NS")
    bad["fixture"]["status"]["short"] = bad_status
    with pytest.raises(ApiFootballError, match="status data"):
        fixture_to_record(bad, retrieved_at_utc=NOW)


@pytest.mark.parametrize("bad_fixture_id", [True, 0, -1, "987"])
def test_fixture_to_record_rejects_malformed_fixture_id(bad_fixture_id):
    bad = fixture(status="NS")
    bad["fixture"]["id"] = bad_fixture_id
    with pytest.raises(ApiFootballError, match="provider ID"):
        fixture_to_record(bad, retrieved_at_utc=NOW)


def test_fetch_completed_fixtures_page_returns_one_page_and_total():
    requests = []

    def opener(request, timeout):
        requests.append(request)
        return FakeResponse({
            "errors": [],
            "paging": {"current": 2, "total": 3},
            "response": [fixture(fixture_id=222)],
        })

    client = ApiFootballClient("test-secret", opener=opener, sleep=lambda _: None)
    rows, total = client.fetch_completed_fixtures_page(
        "2026-12-18", page=2, timezone_name="Africa/Lagos"
    )
    assert len(rows) == 1
    assert rows[0]["fixture"]["id"] == 222
    assert total == 3
    assert len(requests) == 1
    assert "page=2" in requests[0].full_url
    assert "timezone=Africa%2FLagos" in requests[0].full_url


def test_fetch_completed_fixtures_page_rejects_inconsistent_pagination():
    client = ApiFootballClient(
        "test-secret",
        opener=lambda request, timeout: FakeResponse({
            "errors": [],
            "paging": {"current": 1, "total": 0},
            "response": [],
        }),
        sleep=lambda _: None,
    )
    with pytest.raises(ApiFootballError, match="inconsistent pagination"):
        client.fetch_completed_fixtures_page("2026-12-18", page=1)


@pytest.mark.parametrize("page", [0, -1, True, 1.5])
def test_fetch_completed_fixtures_page_rejects_invalid_page_numbers(page):
    client = ApiFootballClient("test-secret")
    with pytest.raises(ValueError, match="positive integer"):
        client.fetch_completed_fixtures_page("2026-12-18", page=page)


@pytest.mark.parametrize("status_code", [400, 401, 403, 404, 429, 500])
def test_http_provider_errors_retain_status_code_for_retry_policy(status_code):
    def opener(request, timeout):
        raise HTTPError(
            request.full_url, status_code, "provider error", None, BytesIO(b"private body")
        )

    client = ApiFootballClient("private-key", opener=opener, sleep=lambda _: None, max_retries=0)
    with pytest.raises(ApiFootballError) as error:
        client.fetch_completed_fixtures_page("2026-12-18")
    assert error.value.status_code == status_code
    assert "private body" not in str(error.value)
    assert "private-key" not in str(error.value)


def test_api_football_persists_each_http_retry_without_storing_query_or_key(tmp_path):
    from email.message import Message

    base = datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc)
    ticks = iter([base, base + timedelta(seconds=1), base + timedelta(seconds=2),
                  base + timedelta(seconds=3), base + timedelta(seconds=4),
                  base + timedelta(seconds=5)])
    calls = []

    def opener(request, timeout):
        calls.append(request)
        if len(calls) == 1:
            raise HTTPError(
                request.full_url, 503, "temporary failure", Message(),
                BytesIO(b'{"error":"retry"}'),
            )
        return FakeResponse({
            "errors": [], "response": [],
            "paging": {"current": 1, "total": 1},
        })

    transport_ledger = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    client = ApiFootballClient(
        "private-api-key", opener=opener, sleep=lambda _: None, max_retries=1,
        transport_attempt_ledger=transport_ledger,
        transport_clock=lambda: next(ticks),
    )
    assert client.fetch_completed_fixtures("2026-12-28") == []
    rows = sorted(transport_ledger.recent(), key=lambda row: row["retry_index"])
    assert len(rows) == 2
    assert [row["retry_index"] for row in rows] == [0, 1]
    assert [row["http_status"] for row in rows] == [503, 200]
    assert [row["raw_payload"] for row in rows] == [
        b'{"error":"retry"}',
        b'{"errors": [], "response": [], "paging": {"current": 1, "total": 1}}',
    ]
    assert rows[0]["request_id"] == rows[1]["request_id"]
    assert all(row["source_endpoint"] == "https://v3.football.api-sports.io/fixtures" for row in rows)
    assert all("private-api-key" not in row["provenance_json"] for row in rows)
    assert all("2026-12-28" not in row["provenance_json"] for row in rows)
    assert all(len(row["provenance_json"]) > 0 for row in rows)


def test_api_football_persists_connection_failure_then_success(tmp_path):
    base = datetime(2026, 12, 28, 9, 0, tzinfo=timezone.utc)
    ticks = iter([base, base + timedelta(seconds=1), base + timedelta(seconds=2),
                  base + timedelta(seconds=3), base + timedelta(seconds=4)])
    calls = []

    def opener(request, timeout):
        calls.append(request)
        if len(calls) == 1:
            raise TimeoutError("private socket detail")
        return FakeResponse({
            "errors": [], "response": [],
            "paging": {"current": 1, "total": 1},
        })

    transport_ledger = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    client = ApiFootballClient(
        "private-api-key", opener=opener, sleep=lambda _: None, max_retries=1,
        transport_attempt_ledger=transport_ledger,
        transport_clock=lambda: next(ticks),
    )
    assert client.fetch_completed_fixtures("2026-12-28") == []
    rows = sorted(transport_ledger.recent(), key=lambda row: row["retry_index"])
    assert len(rows) == 2
    assert [row["retry_index"] for row in rows] == [0, 1]
    assert [row["outcome"] for row in rows] == ["transport_error", "http_response"]
    assert rows[0]["error_code"] == "TimeoutError"
    assert rows[0]["http_status"] is None
    assert rows[0]["response_received_at_utc"] is None
    assert rows[0]["raw_payload"] is None
    assert rows[1]["http_status"] == 200
    assert "private socket detail" not in rows[0]["provenance_json"]


def test_api_football_persists_empty_204_response_as_real_http_evidence(tmp_path):
    base = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)
    ticks = iter([base, base + timedelta(seconds=1), base + timedelta(seconds=2)])

    class NoContentResponse(FakeResponse):
        status = 204

        def read(self):
            return b""

    transport_ledger = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    client = ApiFootballClient(
        "private-api-key",
        opener=lambda request, timeout: NoContentResponse({}),
        transport_attempt_ledger=transport_ledger,
        transport_clock=lambda: next(ticks),
    )
    assert client.fetch_completed_fixtures("2026-12-28") == []
    row = transport_ledger.recent()[0]
    assert row["outcome"] == "http_response"
    assert row["http_status"] == 204
    assert row["raw_payload"] == b""
    assert row["raw_payload_sha256"] == hashlib.sha256(b"").hexdigest()


def test_api_football_persists_non_retryable_auth_response_once(tmp_path):
    from email.message import Message

    base = datetime(2026, 12, 28, 11, 0, tzinfo=timezone.utc)
    ticks = iter([base, base + timedelta(seconds=1), base + timedelta(seconds=2)])
    calls = []

    def opener(request, timeout):
        calls.append(request)
        raise HTTPError(
            request.full_url, 401, "unauthorized", Message(),
            BytesIO(b'{"error":"not authorized"}'),
        )

    transport_ledger = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    client = ApiFootballClient(
        "private-api-key", opener=opener, max_retries=2,
        transport_attempt_ledger=transport_ledger,
        transport_clock=lambda: next(ticks),
    )
    with pytest.raises(ApiFootballError, match="HTTP 401"):
        client.fetch_completed_fixtures("2026-12-28")
    rows = transport_ledger.recent()
    assert len(calls) == len(rows) == 1
    assert rows[0]["retry_index"] == 0
    assert rows[0]["http_status"] == 401
    assert rows[0]["raw_payload"] == b'{"error":"not authorized"}'
    assert rows[0]["error_code"] == "http_401"
    assert "private-api-key" not in rows[0]["provenance_json"]


def test_api_football_distinguishes_http_body_read_failure_from_connection_failure(tmp_path):
    base = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    ticks = iter([base, base + timedelta(seconds=1), base + timedelta(seconds=2)])

    class BrokenBodyResponse(FakeResponse):
        status = 200

        def read(self):
            raise TimeoutError("response body stream interrupted")

    transport_ledger = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    client = ApiFootballClient(
        "private-api-key",
        opener=lambda request, timeout: BrokenBodyResponse({}),
        max_retries=0,
        transport_attempt_ledger=transport_ledger,
        transport_clock=lambda: next(ticks),
    )
    with pytest.raises(ApiFootballError, match="Could not read API-Football response"):
        client.fetch_completed_fixtures("2026-12-28")
    row = transport_ledger.recent()[0]
    assert row["outcome"] == "response_read_error"
    assert row["http_status"] == 200
    assert row["response_received_at_utc"] == (base + timedelta(seconds=1)).isoformat()
    assert row["raw_payload"] is None
    assert row["error_code"] == "response_read_TimeoutError"


@pytest.mark.parametrize(
    "base_url",
    [
        "http://provider.example/v3",
        "https://user:pass@provider.example/v3",
        "https://provider.example/v3?token=secret",
        "https://[::1/v3",
    ],
)
def test_transport_capture_rejects_unsafe_base_url_before_request(tmp_path, base_url):
    transport_ledger = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    called = []

    def opener(request, timeout):
        called.append(request)
        raise AssertionError("unsafe base URL must be rejected before network access")

    with pytest.raises(ValueError, match="base_url"):
        ApiFootballClient(
            "private-api-key", base_url=base_url, opener=opener,
            transport_attempt_ledger=transport_ledger,
        )
    assert called == []
