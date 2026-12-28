from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.data.result_poll_ledger import (
    ResultPollLedger,
    ResultPollResponse,
    execute_result_poll,
)


BASE = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)
ENDPOINT = "https://provider.example/api/fixtures/fixture-1"
PROVENANCE = {"source": "approved-test-fixture", "collector": "offline-test"}


def clock_sequence(*values):
    iterator = iter(values)
    return lambda: next(iterator)


def append(ledger, *, state, minute, poll_id=None, collection_kind="prospective"):
    at = BASE + timedelta(minutes=minute)
    return ledger.append(
        provider_id="provider-a",
        provider_fixture_id="fixture-a",
        canonical_fixture_id=None,
        request_started_at_utc=at,
        response_received_at_utc=at + timedelta(seconds=2),
        ledger_recorded_at_utc=at + timedelta(seconds=3),
        source_endpoint=ENDPOINT,
        http_status=200,
        raw_payload=state.encode(),
        result_state=state,
        provenance=PROVENANCE,
        poll_id=poll_id,
        collection_kind=collection_kind,
    )


def test_transport_boundary_timestamps_and_exact_payload_are_persisted(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    started = BASE
    received = BASE + timedelta(seconds=4)
    recorded = BASE + timedelta(seconds=5)
    poll_id = execute_result_poll(
        ledger,
        provider_id="provider-a",
        provider_fixture_id="fixture-a",
        canonical_fixture_id=None,
        source_endpoint=ENDPOINT,
        transport=lambda: ResultPollResponse(200, b'{"status":"completed"}', "completed"),
        clock=clock_sequence(started, received, recorded),
        provenance=PROVENANCE,
    )
    row = ledger.attempts("provider-a", "fixture-a")[0]
    assert row["poll_id"] == poll_id
    assert row["request_started_at_utc"] == started.isoformat()
    assert row["response_received_at_utc"] == received.isoformat()
    assert row["ledger_recorded_at_utc"] == recorded.isoformat()
    assert row["raw_payload"] == b'{"status":"completed"}'
    assert len(row["raw_payload_sha256"]) == 64


def test_transport_error_is_durably_recorded_without_success_payload_then_reraised(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    times = clock_sequence(BASE, BASE + timedelta(seconds=8), BASE + timedelta(seconds=9))

    def fail():
        raise TimeoutError("private transport detail")

    with pytest.raises(TimeoutError):
        execute_result_poll(
            ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, source_endpoint=ENDPOINT,
            transport=fail, clock=times, provenance=PROVENANCE,
        )
    row = ledger.attempts("provider-a", "fixture-a")[0]
    assert row["result_state"] == "poll_error"
    assert row["error_code"] == "TimeoutError"
    assert row["response_received_at_utc"] is None
    assert row["ledger_recorded_at_utc"] == (BASE + timedelta(seconds=8)).isoformat()
    assert row["raw_payload"] is None
    assert row["raw_payload_sha256"] is None


def test_availability_interval_uses_last_pre_completion_observation(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    append(ledger, state="not_settled", minute=0)
    append(ledger, state="unknown", minute=1)
    append(ledger, state="not_settled", minute=3)
    append(ledger, state="completed", minute=8)
    append(ledger, state="corrected", minute=12)
    interval = ledger.availability_interval("provider-a", "fixture-a")
    assert interval.last_not_settled_at_utc == (BASE + timedelta(minutes=3, seconds=2)).isoformat()
    assert interval.first_completed_at_utc == (BASE + timedelta(minutes=8, seconds=2)).isoformat()
    assert interval.interval_seconds == 300
    assert interval.first_completed_is_upper_bound is True


def test_historical_backfill_is_excluded_from_prospective_interval(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    append(ledger, state="completed", minute=0, collection_kind="historical_backfill")
    append(ledger, state="not_settled", minute=1)
    assert ledger.availability_interval("provider-a", "fixture-a").first_completed_at_utc is None


def test_append_only_and_duplicate_replay_is_rejected(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    poll_id = "e8e82b19-32d2-4cde-a1a1-c3b84a7b0e42"
    append(ledger, state="completed", minute=0, poll_id=poll_id)
    with pytest.raises(sqlite3.IntegrityError):
        append(ledger, state="completed", minute=0, poll_id=poll_id)
    with sqlite3.connect(ledger.database) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE result_poll_attempts SET result_state='corrected'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM result_poll_attempts")


@pytest.mark.parametrize(
    "field,value",
    [
        ("request_started_at_utc", datetime(2026, 12, 20, 8, 0)),
        ("response_received_at_utc", datetime(2026, 12, 20, 8, 0)),
        ("ledger_recorded_at_utc", datetime(2026, 12, 20, 8, 0)),
    ],
)
def test_naive_timestamps_are_rejected(tmp_path, field, value):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    values = dict(
        provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, request_started_at_utc=BASE,
        response_received_at_utc=BASE + timedelta(seconds=1),
        ledger_recorded_at_utc=BASE + timedelta(seconds=2),
        source_endpoint=ENDPOINT, http_status=200, raw_payload=b"{}",
        result_state="unknown", provenance=PROVENANCE,
    )
    values[field] = value
    with pytest.raises(ValueError, match="timezone-aware"):
        ledger.append(**values)


def test_inconsistent_timestamp_order_is_rejected(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    with pytest.raises(ValueError, match="response receipt"):
        ledger.append(
            provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None,
            request_started_at_utc=BASE + timedelta(seconds=2),
            response_received_at_utc=BASE,
            ledger_recorded_at_utc=BASE + timedelta(seconds=3),
            source_endpoint=ENDPOINT, http_status=200, raw_payload=b"{}",
            result_state="unknown", provenance=PROVENANCE,
        )


def test_restart_preserves_all_state_transitions_and_missed_poll_gap(tmp_path):
    path = tmp_path / "polls.sqlite"
    ledger = ResultPollLedger(path)
    append(ledger, state="not_settled", minute=0)
    append(ledger, state="not_settled", minute=20)
    append(ledger, state="completed", minute=90)
    reopened = ResultPollLedger(path)
    rows = reopened.attempts("provider-a", "fixture-a")
    assert [row["result_state"] for row in rows] == [
        "not_settled", "not_settled", "completed"
    ]
    assert reopened.availability_interval("provider-a", "fixture-a").interval_seconds == 4200


def test_unknown_or_corrected_observations_do_not_overwrite_first_completion(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    append(ledger, state="not_settled", minute=0)
    append(ledger, state="completed", minute=4)
    append(ledger, state="corrected", minute=6)
    append(ledger, state="unknown", minute=7)
    interval = ledger.availability_interval("provider-a", "fixture-a")
    assert interval.first_completed_at_utc == (BASE + timedelta(minutes=4, seconds=2)).isoformat()


def test_failed_poll_requires_error_code_and_no_body(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    with pytest.raises(ValueError, match="failed polls"):
        ledger.append(
            provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, request_started_at_utc=BASE,
            response_received_at_utc=BASE + timedelta(seconds=1),
            ledger_recorded_at_utc=BASE + timedelta(seconds=2),
            source_endpoint=ENDPOINT, http_status=None, raw_payload=b"error",
            result_state="poll_error", provenance=PROVENANCE,
        )


def test_non_2xx_response_is_preserved_as_failed_attempt_not_result(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    execute_result_poll(
        ledger,
        provider_id="provider-a",
        provider_fixture_id="fixture-a",
        canonical_fixture_id=None,
        source_endpoint=ENDPOINT,
        transport=lambda: ResultPollResponse(503, b"temporarily unavailable", "completed"),
        clock=clock_sequence(
            BASE, BASE + timedelta(seconds=4), BASE + timedelta(seconds=5)
        ),
        provenance=PROVENANCE,
    )
    row = ledger.attempts("provider-a", "fixture-a")[0]
    assert row["result_state"] == "poll_error"
    assert row["http_status"] == 503
    assert row["error_code"] == "http_status_503"
    assert row["raw_payload"] == b"temporarily unavailable"
    assert row["raw_payload_sha256"] is not None
    assert ledger.availability_interval("provider-a", "fixture-a").first_completed_at_utc is None


def test_malformed_transport_return_is_recorded_as_failed_attempt(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    with pytest.raises(TypeError, match="ResultPollResponse"):
        execute_result_poll(
            ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, source_endpoint=ENDPOINT,
            transport=lambda: {"status": 200},
            clock=clock_sequence(BASE, BASE + timedelta(seconds=2), BASE + timedelta(seconds=3)),
            provenance=PROVENANCE,
        )
    row = ledger.attempts("provider-a", "fixture-a")[0]
    assert row["result_state"] == "poll_error"
    assert row["error_code"] == "invalid_transport_response"
    assert row["response_received_at_utc"] is None
    assert row["raw_payload"] is None



@pytest.mark.parametrize("provider_state", ["finished", "FT", "", None, 17])
def test_unrecognized_provider_state_is_preserved_as_unknown(tmp_path, provider_state):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    raw = b'{"status":"provider-specific-new-state"}'
    execute_result_poll(
        ledger,
        provider_id="provider-a",
        provider_fixture_id="fixture-a",
        canonical_fixture_id=None,
        source_endpoint=ENDPOINT,
        transport=lambda: ResultPollResponse(200, raw, provider_state),
        clock=clock_sequence(
            BASE, BASE + timedelta(seconds=4), BASE + timedelta(seconds=5)
        ),
        provenance=PROVENANCE,
    )
    row = ledger.attempts("provider-a", "fixture-a")[0]
    assert row["result_state"] == "unknown"
    assert row["raw_payload"] == raw
    assert row["provenance_json"].find("unrecognized_provider_state_to_unknown") >= 0
    assert ledger.availability_interval("provider-a", "fixture-a").first_completed_at_utc is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("canonical_fixture_id", 123),
        ("canonical_fixture_id", True),
        ("canonical_fixture_id", ""),
        ("result_state", []),
        ("result_state", {}),
        ("collection_kind", []),
        ("collection_kind", {}),
    ],
)
def test_invalid_enum_and_canonical_id_types_fail_with_value_error(tmp_path, field, value):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    values = dict(
        provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, request_started_at_utc=BASE,
        response_received_at_utc=BASE + timedelta(seconds=1),
        ledger_recorded_at_utc=BASE + timedelta(seconds=2),
        source_endpoint=ENDPOINT, http_status=200, raw_payload=b"{}",
        result_state="unknown", provenance=PROVENANCE,
    )
    values[field] = value
    with pytest.raises(ValueError):
        ledger.append(**values)
    assert ledger.attempts("provider-a", "fixture-a") == ()


@pytest.mark.parametrize("poll_id", ["", "   ", 123, True, []])
def test_explicit_malformed_poll_id_is_rejected_instead_of_replaced(tmp_path, poll_id):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    with pytest.raises(ValueError, match="poll_id"):
        ledger.append(
            provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, request_started_at_utc=BASE,
            response_received_at_utc=BASE + timedelta(seconds=1),
            ledger_recorded_at_utc=BASE + timedelta(seconds=2),
            source_endpoint=ENDPOINT, http_status=200, raw_payload=b"{}",
            result_state="unknown", provenance=PROVENANCE, poll_id=poll_id,
        )
    assert ledger.attempts("provider-a", "fixture-a") == ()


def test_omitted_poll_id_still_generates_a_valid_uuid(tmp_path):
    import uuid

    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    poll_id = append(ledger, state="unknown", minute=0)
    assert str(uuid.UUID(poll_id)) == poll_id


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://provider.example/api/fixtures",
        "https://user:secret@provider.example/api/fixtures",
        "https://provider.example/api/fixtures?token=secret",
        "https://provider.example/api/fixtures#fragment",
    ],
)
def test_endpoint_rejects_non_tls_or_embedded_secret_material(tmp_path, endpoint):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    with pytest.raises(ValueError, match="source_endpoint"):
        ledger.append(
            provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, request_started_at_utc=BASE,
            response_received_at_utc=BASE + timedelta(seconds=1),
            ledger_recorded_at_utc=BASE + timedelta(seconds=2),
            source_endpoint=endpoint, http_status=200, raw_payload=b"{}",
            result_state="unknown", provenance=PROVENANCE,
        )
    assert ledger.attempts("provider-a", "fixture-a") == ()


@pytest.mark.parametrize("error_code", [0, True, [], {}, ""])
def test_failed_poll_rejects_malformed_error_code(tmp_path, error_code):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    with pytest.raises(ValueError, match="error_code"):
        ledger.append(
            provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, request_started_at_utc=BASE,
            response_received_at_utc=None,
            ledger_recorded_at_utc=BASE + timedelta(seconds=1),
            source_endpoint=ENDPOINT, http_status=None, raw_payload=None,
            result_state="poll_error", provenance=PROVENANCE,
            error_code=error_code,
        )
    assert ledger.attempts("provider-a", "fixture-a") == ()


@pytest.mark.parametrize("http_status", ["200", True, 99, 600, 200.0])
def test_ledger_rejects_non_integer_or_out_of_range_http_status(tmp_path, http_status):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    with pytest.raises(ValueError, match="http_status"):
        ledger.append(
            provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, request_started_at_utc=BASE,
            response_received_at_utc=BASE + timedelta(seconds=1),
            ledger_recorded_at_utc=BASE + timedelta(seconds=2),
            source_endpoint=ENDPOINT, http_status=http_status, raw_payload=b"{}",
            result_state="unknown", provenance=PROVENANCE,
        )
    assert ledger.attempts("provider-a", "fixture-a") == ()


@pytest.mark.parametrize(
    "endpoint",
    [None, 12, " ", "https://provider.example:99999/api", "https://provider.example/a b"],
)
def test_endpoint_rejects_malformed_types_ports_and_whitespace(tmp_path, endpoint):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    with pytest.raises(ValueError, match="source_endpoint"):
        ledger.append(
            provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, request_started_at_utc=BASE,
            response_received_at_utc=BASE + timedelta(seconds=1),
            ledger_recorded_at_utc=BASE + timedelta(seconds=2),
            source_endpoint=endpoint, http_status=200, raw_payload=b"{}",
            result_state="unknown", provenance=PROVENANCE,
        )
    assert ledger.attempts("provider-a", "fixture-a") == ()


@pytest.mark.parametrize(
    "response",
    [
        ResultPollResponse("200", b"{}", "completed"),
        ResultPollResponse(True, b"{}", "completed"),
        ResultPollResponse(200, "not-bytes", "completed"),
    ],
)
def test_invalid_response_fields_are_recorded_as_transport_errors(tmp_path, response):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    with pytest.raises(TypeError, match="exact response bytes"):
        execute_result_poll(
            ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, source_endpoint=ENDPOINT,
            transport=lambda: response,
            clock=clock_sequence(BASE, BASE + timedelta(seconds=2), BASE + timedelta(seconds=3)),
            provenance=PROVENANCE,
        )
    row = ledger.attempts("provider-a", "fixture-a")[0]
    assert row["result_state"] == "poll_error"
    assert row["error_code"] == "invalid_transport_response"
    assert row["raw_payload"] is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("request_started_at_utc", "2026-12-20T08:00:00+00:00"),
        ("response_received_at_utc", "2026-12-20T08:00:01+00:00"),
        ("ledger_recorded_at_utc", "2026-12-20T08:00:02+00:00"),
    ],
)
def test_ledger_rejects_timestamp_strings_instead_of_crashing(tmp_path, field, value):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    values = dict(
        provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, request_started_at_utc=BASE,
        response_received_at_utc=BASE + timedelta(seconds=1),
        ledger_recorded_at_utc=BASE + timedelta(seconds=2),
        source_endpoint=ENDPOINT, http_status=200, raw_payload=b"{}",
        result_state="unknown", provenance=PROVENANCE,
    )
    values[field] = value
    with pytest.raises(ValueError, match=field):
        ledger.append(**values)
    assert ledger.attempts("provider-a", "fixture-a") == ()


@pytest.mark.parametrize("clock_value", ["2026-12-20T08:00:00+00:00", None, 123])
def test_transport_clock_rejects_non_datetime_values(tmp_path, clock_value):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    with pytest.raises(ValueError, match="clock"):
        execute_result_poll(
            ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, source_endpoint=ENDPOINT,
            transport=lambda: ResultPollResponse(200, b"{}", "completed"),
            clock=lambda: clock_value, provenance=PROVENANCE,
        )
    assert ledger.attempts("provider-a", "fixture-a") == ()


@pytest.mark.parametrize(
    "endpoint",
    ["https://[::1/api/fixtures", "https://provider.example:99999/api"],
)
def test_endpoint_rejects_malformed_authority_syntax(tmp_path, endpoint):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    with pytest.raises(ValueError, match="source_endpoint"):
        ledger.append(
            provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, request_started_at_utc=BASE,
            response_received_at_utc=BASE + timedelta(seconds=1),
            ledger_recorded_at_utc=BASE + timedelta(seconds=2),
            source_endpoint=endpoint, http_status=200, raw_payload=b"{}",
            result_state="unknown", provenance=PROVENANCE,
        )
    assert ledger.attempts("provider-a", "fixture-a") == ()
