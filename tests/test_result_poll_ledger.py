from concurrent.futures import ThreadPoolExecutor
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
        ledger_append_started_at_utc=at + timedelta(seconds=3),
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
    assert row["ledger_append_started_at_utc"] == recorded.isoformat()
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


def test_observed_completion_is_eligible_only_after_upper_bound(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    append(ledger, state="not_settled", minute=0)
    append(ledger, state="completed", minute=8)
    interval = ledger.availability_interval("provider-a", "fixture-a")
    upper_bound = BASE + timedelta(minutes=8, seconds=2)

    assert interval.is_observed_completed_by(upper_bound) is True
    assert interval.is_observed_completed_by(upper_bound - timedelta(microseconds=1)) is False
    assert interval.is_observed_completed_by(
        upper_bound.astimezone(timezone(timedelta(hours=1)))
    ) is True


def test_missing_completion_evidence_fails_closed_at_any_cutoff(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    append(ledger, state="not_settled", minute=0)
    interval = ledger.availability_interval("provider-a", "fixture-a")

    assert interval.first_completed_at_utc is None
    assert interval.is_observed_completed_by(BASE + timedelta(days=365)) is False


def test_observed_completion_cutoff_requires_timezone_aware_datetime(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    append(ledger, state="completed", minute=0)
    interval = ledger.availability_interval("provider-a", "fixture-a")

    with pytest.raises(ValueError, match="timezone-aware"):
        interval.is_observed_completed_by(datetime(2026, 12, 20, 9, 0))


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
        ("ledger_append_started_at_utc", datetime(2026, 12, 20, 8, 0)),
    ],
)
def test_naive_timestamps_are_rejected(tmp_path, field, value):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    values = dict(
        provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, request_started_at_utc=BASE,
        response_received_at_utc=BASE + timedelta(seconds=1),
        ledger_append_started_at_utc=BASE + timedelta(seconds=2),
        source_endpoint=ENDPOINT, http_status=200, raw_payload=b"{}",
        result_state="unknown", provenance=PROVENANCE,
    )
    values[field] = value
    with pytest.raises(ValueError, match="timezone-aware"):
        ledger.append(**values)


def test_inconsistent_timestamp_order_is_rejected(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    with pytest.raises(ValueError, match="wall-clock ordering"):
        ledger.append(
            provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None,
            request_started_at_utc=BASE + timedelta(seconds=2),
            response_received_at_utc=BASE,
            ledger_append_started_at_utc=BASE + timedelta(seconds=3),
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
            ledger_append_started_at_utc=BASE + timedelta(seconds=2),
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


def test_malformed_transport_object_is_recorded_as_failed_attempt(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    execute_result_poll(
        ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, source_endpoint=ENDPOINT,
        transport=lambda: {"http_status": 200, "body": b"{}", "state": "completed"},
        clock=clock_sequence(BASE, BASE + timedelta(seconds=2), BASE + timedelta(seconds=3)),
        provenance=PROVENANCE,
    )
    row = ledger.attempts("provider-a", "fixture-a")[0]
    assert row["result_state"] == "poll_error"
    assert row["error_code"] == "invalid_transport_response"
    assert row["raw_payload"] is None


@pytest.mark.parametrize(
    "response",
    [
        ResultPollResponse(True, b"{}", "completed"),
        ResultPollResponse("200", b"{}", "completed"),
        ResultPollResponse(200, "not-bytes", "completed"),
        ResultPollResponse(200, b"{}", []),
        ResultPollResponse(200, b"", "completed"),
    ],
)
def test_malformed_transport_fields_are_recorded_without_success_classification(tmp_path, response):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    execute_result_poll(
        ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, source_endpoint=ENDPOINT,
        transport=lambda: response,
        clock=clock_sequence(BASE, BASE + timedelta(seconds=2), BASE + timedelta(seconds=3)),
        provenance=PROVENANCE,
    )
    row = ledger.attempts("provider-a", "fixture-a")[0]
    assert row["result_state"] == "poll_error"
    assert row["error_code"] in {"malformed_transport_response", "empty_success_payload"}
    assert ledger.availability_interval("provider-a", "fixture-a").first_completed_at_utc is None


def test_explicit_poll_id_rejects_replay_of_same_logical_attempt(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    poll_id = "d53b97d2-90c9-42f2-8aab-2b9d2b3e18a1"
    def invoke():
        return execute_result_poll(
            ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, source_endpoint=ENDPOINT,
            transport=lambda: ResultPollResponse(200, b"{}", "unknown"),
            clock=clock_sequence(BASE, BASE + timedelta(seconds=2), BASE + timedelta(seconds=3)),
            provenance=PROVENANCE, poll_id=poll_id,
        )
    invoke()
    with pytest.raises(sqlite3.IntegrityError):
        invoke()
    assert len(ledger.attempts("provider-a", "fixture-a")) == 1



def test_legacy_timestamp_column_is_migrated_without_losing_rows(tmp_path):
    path = tmp_path / "polls.sqlite"
    ledger = ResultPollLedger(path)
    append(ledger, state="not_settled", minute=0)
    with sqlite3.connect(path) as db:
        db.execute(
            "ALTER TABLE result_poll_attempts "
            "RENAME COLUMN ledger_append_started_at_utc TO ledger_recorded_at_utc"
        )
    migrated = ResultPollLedger(path)
    row = migrated.attempts("provider-a", "fixture-a")[0]
    assert row["ledger_append_started_at_utc"] == (BASE + timedelta(seconds=3)).isoformat()


def test_monotonic_elapsed_is_recorded_independently_of_wall_clock(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    ticks = iter([10000, 13500])
    execute_result_poll(
        ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, source_endpoint=ENDPOINT,
        transport=lambda: ResultPollResponse(200, b"{}", "completed"),
        clock=clock_sequence(BASE, BASE + timedelta(seconds=2), BASE + timedelta(seconds=3)),
        monotonic_clock=lambda: next(ticks), provenance=PROVENANCE,
    )
    row = ledger.attempts("provider-a", "fixture-a")[0]
    assert row["transport_elapsed_ns"] == 3500
    assert row["result_state"] == "completed"


def test_wall_clock_rollback_is_preserved_as_failed_attempt(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    execute_result_poll(
        ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, source_endpoint=ENDPOINT,
        transport=lambda: ResultPollResponse(200, b'{"state":"completed"}', "completed"),
        clock=clock_sequence(BASE, BASE - timedelta(seconds=2), BASE - timedelta(seconds=1)),
        monotonic_clock=iter([100, 200]).__next__, provenance=PROVENANCE,
    )
    row = ledger.attempts("provider-a", "fixture-a")[0]
    assert row["result_state"] == "poll_error"
    assert row["error_code"] == "wall_clock_order_anomaly"
    assert row["transport_elapsed_ns"] == 100
    assert row["raw_payload"] == b'{"state":"completed"}'


def test_monotonic_clock_rollback_is_preserved_as_failed_attempt(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    ticks = iter([200, 100])
    execute_result_poll(
        ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, source_endpoint=ENDPOINT,
        transport=lambda: ResultPollResponse(200, b"{}", "completed"),
        clock=clock_sequence(BASE, BASE + timedelta(seconds=2), BASE + timedelta(seconds=3)),
        monotonic_clock=lambda: next(ticks), provenance=PROVENANCE,
    )
    row = ledger.attempts("provider-a", "fixture-a")[0]
    assert row["result_state"] == "poll_error"
    assert row["error_code"] == "monotonic_clock_anomaly"
    assert row["transport_elapsed_ns"] is None


def test_invalid_monotonic_clock_start_fails_before_transport(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    called = []
    with pytest.raises(ValueError, match="monotonic clock"):
        execute_result_poll(
            ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, source_endpoint=ENDPOINT,
            transport=lambda: called.append(True),
            clock=clock_sequence(BASE), monotonic_clock=lambda: True,
            provenance=PROVENANCE,
        )
    assert called == []


def test_schema_upgrade_adds_monotonic_elapsed_column_without_losing_rows(tmp_path):
    path = tmp_path / "polls.sqlite"
    ledger = ResultPollLedger(path)
    append(ledger, state="not_settled", minute=0)
    with sqlite3.connect(path) as db:
        db.execute("ALTER TABLE result_poll_attempts DROP COLUMN transport_elapsed_ns")
    upgraded = ResultPollLedger(path)
    row = upgraded.attempts("provider-a", "fixture-a")[0]
    assert row["result_state"] == "not_settled"
    assert row["transport_elapsed_ns"] is None


def test_concurrent_duplicate_attempt_id_has_one_durable_winner(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    poll_id = "7a4a2b0f-b47f-4c0a-9c41-bb4a3a9d09d1"

    def write_attempt():
        return append(ledger, state="unknown", minute=1, poll_id=poll_id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(write_attempt) for _ in range(2)]
    outcomes = []
    for future in futures:
        try:
            outcomes.append(future.result())
        except sqlite3.IntegrityError:
            outcomes.append("duplicate")
    assert outcomes.count("duplicate") == 1
    assert len(ledger.attempts("provider-a", "fixture-a")) == 1


@pytest.mark.parametrize("field,value", [
    ("request_started_at_utc", None),
    ("response_received_at_utc", "not-a-datetime"),
    ("ledger_append_started_at_utc", 123),
])
def test_timestamp_fields_reject_non_datetime_values(tmp_path, field, value):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    values = dict(
        provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, request_started_at_utc=BASE,
        response_received_at_utc=BASE + timedelta(seconds=1),
        ledger_append_started_at_utc=BASE + timedelta(seconds=2),
        source_endpoint=ENDPOINT, http_status=200, raw_payload=b"{}",
        result_state="unknown", provenance=PROVENANCE,
    )
    values[field] = value
    with pytest.raises(TypeError, match="datetime"):
        ledger.append(**values)


@pytest.mark.parametrize("field,value", [
    ("source_endpoint", None),
    ("source_endpoint", 12),
    ("canonical_fixture_id", []),
    ("collection_kind", []),
    ("poll_id", {}),
    ("error_code", []),
    ("provenance", {}),
])
def test_malformed_identity_and_provenance_inputs_fail_closed(tmp_path, field, value):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    values = dict(
        provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, request_started_at_utc=BASE,
        response_received_at_utc=BASE + timedelta(seconds=1),
        ledger_append_started_at_utc=BASE + timedelta(seconds=2),
        source_endpoint=ENDPOINT, http_status=200, raw_payload=b"{}",
        result_state="unknown", provenance=PROVENANCE,
    )
    values[field] = value
    with pytest.raises((TypeError, ValueError)):
        ledger.append(**values)


def test_execute_poll_rejects_non_datetime_receipt_clock_without_fabricating_event(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    calls = iter([BASE, "invalid-receipt"])
    with pytest.raises(TypeError, match="response receipt"):
        execute_result_poll(
            ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, source_endpoint=ENDPOINT,
            transport=lambda: ResultPollResponse(200, b"{}", "completed"),
            clock=lambda: next(calls), provenance=PROVENANCE,
        )
    assert ledger.attempts("provider-a", "fixture-a") == ()



def test_logical_attempt_key_deduplicates_duplicate_delivery_after_restart(tmp_path):
    path = tmp_path / "polls.sqlite"
    ledger = ResultPollLedger(path)
    first = ledger.append(
        provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id="match-1", request_started_at_utc=BASE,
        response_received_at_utc=BASE + timedelta(seconds=2),
        ledger_append_started_at_utc=BASE + timedelta(seconds=3),
        source_endpoint=ENDPOINT, http_status=200, raw_payload=b'{"state":"completed"}',
        result_state="completed", provenance=PROVENANCE,
        logical_attempt_key="collector-run-2026-12-24-fixture-a-attempt-1",
    )
    reopened = ResultPollLedger(path)
    duplicate = reopened.append(
        provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id="match-1", request_started_at_utc=BASE + timedelta(seconds=10),
        response_received_at_utc=BASE + timedelta(seconds=12),
        ledger_append_started_at_utc=BASE + timedelta(seconds=13),
        source_endpoint=ENDPOINT, http_status=200, raw_payload=b'{"state":"completed"}',
        result_state="completed", provenance=PROVENANCE,
        logical_attempt_key="collector-run-2026-12-24-fixture-a-attempt-1",
    )
    assert duplicate == first
    assert len(reopened.attempts("provider-a", "fixture-a")) == 1


def test_logical_attempt_key_reuse_with_conflicting_evidence_is_rejected(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    key = "collector-run-2026-12-24-fixture-a-attempt-2"
    append(ledger, state="not_settled", minute=0, poll_id=None)
    ledger.append(
        provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, request_started_at_utc=BASE,
        response_received_at_utc=BASE + timedelta(seconds=2),
        ledger_append_started_at_utc=BASE + timedelta(seconds=3),
        source_endpoint=ENDPOINT, http_status=200, raw_payload=b"completed",
        result_state="completed", provenance=PROVENANCE,
        logical_attempt_key=key,
    )
    with pytest.raises(ValueError, match="conflicting"):
        ledger.append(
            provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, request_started_at_utc=BASE,
            response_received_at_utc=BASE + timedelta(seconds=2),
            ledger_append_started_at_utc=BASE + timedelta(seconds=3),
            source_endpoint=ENDPOINT, http_status=200, raw_payload=b"corrected",
            result_state="corrected", provenance=PROVENANCE,
            logical_attempt_key=key,
        )
    assert len(ledger.attempts("provider-a", "fixture-a")) == 2


def test_distinct_logical_attempt_keys_preserve_repeated_identical_polls(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    ids = []
    for number in (1, 2):
        at = BASE + timedelta(minutes=number)
        ids.append(ledger.append(
            provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, request_started_at_utc=at,
            response_received_at_utc=at + timedelta(seconds=2),
            ledger_append_started_at_utc=at + timedelta(seconds=3),
            source_endpoint=ENDPOINT, http_status=200, raw_payload=b'{"state":"unknown"}',
            result_state="unknown", provenance=PROVENANCE,
            logical_attempt_key=f"collector-run-fixture-a-attempt-{number}",
        ))
    assert ids[0] != ids[1]
    assert len(ledger.attempts("provider-a", "fixture-a")) == 2


def test_concurrent_logical_attempt_delivery_has_one_durable_record(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    key = "scheduler-delivery-fixture-a-2026-12-24T00:00:00Z"

    def write():
        return ledger.append(
            provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, request_started_at_utc=BASE,
            response_received_at_utc=BASE + timedelta(seconds=2),
            ledger_append_started_at_utc=BASE + timedelta(seconds=3),
            source_endpoint=ENDPOINT, http_status=200, raw_payload=b"unknown",
            result_state="unknown", provenance=PROVENANCE,
            logical_attempt_key=key,
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(lambda _: write(), range(4)))
    assert len(set(outcomes)) == 1
    assert len(ledger.attempts("provider-a", "fixture-a")) == 1



@pytest.mark.parametrize("provider_state", ["finished", "FT", ""])
def test_unrecognized_string_provider_state_is_preserved_as_unknown(tmp_path, provider_state):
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
    assert "unrecognized_provider_state_to_unknown" in row["provenance_json"]


@pytest.mark.parametrize("provider_state", [None, 17, []])
def test_non_string_provider_state_is_recorded_as_malformed_poll_error(tmp_path, provider_state):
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
    assert row["result_state"] == "poll_error"
    assert row["error_code"] == "malformed_transport_response"
    assert row["raw_payload"] == raw
