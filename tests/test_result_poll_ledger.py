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
        append_started_at_utc=at + timedelta(seconds=3),
        source_endpoint=ENDPOINT,
        http_status=200,
        raw_payload=state.encode(),
        result_state=state,
        provenance=PROVENANCE,
        poll_id=poll_id,
        collection_kind=collection_kind,
        clock_domain_id="boot-a:monotonic",
        monotonic_received=float(minute * 60 + 2),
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
    assert row["append_started_at_utc"] == recorded.isoformat()
    assert row["transport_elapsed_seconds"] is not None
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
    assert row["append_started_at_utc"] == (BASE + timedelta(seconds=8)).isoformat()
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
        ("append_started_at_utc", datetime(2026, 12, 20, 8, 0)),
    ],
)
def test_naive_timestamps_are_rejected(tmp_path, field, value):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    values = dict(
        provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, request_started_at_utc=BASE,
        response_received_at_utc=BASE + timedelta(seconds=1),
        append_started_at_utc=BASE + timedelta(seconds=2),
        source_endpoint=ENDPOINT, http_status=200, raw_payload=b"{}",
        result_state="unknown", provenance=PROVENANCE,
    )
    values[field] = value
    with pytest.raises(ValueError, match="timezone-aware"):
        ledger.append(**values)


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
            append_started_at_utc=BASE + timedelta(seconds=2),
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
    assert row["response_received_at_utc"] == (BASE + timedelta(seconds=2)).isoformat()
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


def test_same_logical_attempt_replay_returns_original_idempotently(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    kwargs = dict(
        provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, request_started_at_utc=BASE,
        response_received_at_utc=BASE + timedelta(seconds=2),
        append_started_at_utc=BASE + timedelta(seconds=3),
        source_endpoint=ENDPOINT, http_status=200, raw_payload=b'{"status":"completed"}',
        result_state="completed", provenance=PROVENANCE,
        idempotency_key="scheduled-attempt-20261220-fixture-a-001",
    )
    first = ledger.append(**kwargs)
    replay = ledger.append(**kwargs)
    assert replay == first
    assert len(ledger.attempts("provider-a", "fixture-a")) == 1


def test_idempotency_key_cannot_be_reused_for_different_attempt(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    kwargs = dict(
        provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, request_started_at_utc=BASE,
        response_received_at_utc=BASE + timedelta(seconds=2),
        append_started_at_utc=BASE + timedelta(seconds=3),
        source_endpoint=ENDPOINT, http_status=200, raw_payload=b'completed',
        result_state="completed", provenance=PROVENANCE, idempotency_key="logical-attempt-1",
    )
    ledger.append(**kwargs)
    with pytest.raises(ValueError, match="different logical attempt"):
        ledger.append(**{**kwargs, "raw_payload": b"corrected"})


@pytest.mark.parametrize("status,payload", [(True, b"ok"), (99, b"ok"), (600, b"ok"), (200, "not-bytes")])
def test_malformed_response_fields_are_recorded_as_failed_attempt(tmp_path, status, payload):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    with pytest.raises(ValueError, match="invalid status or payload"):
        execute_result_poll(
            ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, source_endpoint=ENDPOINT,
            transport=lambda: ResultPollResponse(status, payload, "completed"),
            clock=clock_sequence(BASE, BASE + timedelta(seconds=2), BASE + timedelta(seconds=3)),
            provenance=PROVENANCE, monotonic_clock=clock_sequence(10.0, 12.0),
        )
    row = ledger.attempts("provider-a", "fixture-a")[0]
    assert row["result_state"] == "poll_error"
    assert row["error_code"] == "malformed_response_fields"
    assert row["response_received_at_utc"] is not None


def test_wall_clock_rollback_does_not_override_monotonic_transport_elapsed(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    earlier = BASE - timedelta(seconds=10)
    execute_result_poll(
        ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, source_endpoint=ENDPOINT,
        transport=lambda: ResultPollResponse(200, b'{"status":"completed"}', "completed"),
        clock=clock_sequence(BASE, earlier, earlier + timedelta(seconds=1)),
        provenance=PROVENANCE, monotonic_clock=clock_sequence(100.0, 104.5),
        idempotency_key="clock-rollback-attempt-1",
    )
    row = ledger.attempts("provider-a", "fixture-a")[0]
    assert row["transport_elapsed_seconds"] == 4.5
    assert row["response_received_at_utc"] == earlier.isoformat()


def test_monotonic_clock_rollback_is_rejected_and_attempt_is_preserved(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    with pytest.raises(ValueError, match="monotonic clock moved backwards"):
        execute_result_poll(
            ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, source_endpoint=ENDPOINT,
            transport=lambda: ResultPollResponse(200, b"{}", "unknown"),
            clock=clock_sequence(BASE, BASE + timedelta(seconds=1), BASE + timedelta(seconds=2)),
            provenance=PROVENANCE, monotonic_clock=clock_sequence(10.0, 9.0),
        )
    row = ledger.attempts("provider-a", "fixture-a")[0]
    assert row["result_state"] == "poll_error"
    assert row["error_code"] == "monotonic_clock_moved_backwards"
    assert row["response_received_at_utc"] == (BASE + timedelta(seconds=1)).isoformat()
    assert row["raw_payload"] is None


@pytest.mark.parametrize("samples", [(float("nan"), 2.0), (1.0, float("inf")), (True, 2.0)])
def test_invalid_monotonic_sample_preserves_completed_transport_attempt(tmp_path, samples):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    with pytest.raises(ValueError, match="monotonic clock"):
        execute_result_poll(
            ledger, provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, source_endpoint=ENDPOINT,
            transport=lambda: ResultPollResponse(200, b'{"status":"completed"}', "completed"),
            clock=clock_sequence(BASE, BASE + timedelta(seconds=1), BASE + timedelta(seconds=2)),
            provenance=PROVENANCE, monotonic_clock=clock_sequence(*samples),
        )
    row = ledger.attempts("provider-a", "fixture-a")[0]
    assert row["result_state"] == "poll_error"
    assert row["error_code"] == "invalid_monotonic_clock_sample"
    assert row["response_received_at_utc"] == (BASE + timedelta(seconds=1)).isoformat()
    assert row["raw_payload"] is None


def test_identical_payload_from_distinct_polls_remains_distinct(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    first = append(ledger, state="completed", minute=0)
    second = append(ledger, state="completed", minute=1)
    assert first != second
    assert len(ledger.attempts("provider-a", "fixture-a")) == 2


def test_concurrent_replay_of_same_logical_attempt_is_idempotent(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    kwargs = dict(
        provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, request_started_at_utc=BASE,
        response_received_at_utc=BASE + timedelta(seconds=2),
        append_started_at_utc=BASE + timedelta(seconds=3),
        source_endpoint=ENDPOINT, http_status=200, raw_payload=b"completed",
        result_state="completed", provenance=PROVENANCE,
        idempotency_key="concurrent-logical-attempt-1",
    )
    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(lambda _: ledger.append(**kwargs), range(16)))
    assert len(set(ids)) == 1
    assert len(ledger.attempts("provider-a", "fixture-a")) == 1


def test_concurrent_distinct_polls_are_all_preserved(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    def write(minute):
        at = BASE + timedelta(minutes=minute)
        return ledger.append(
            provider_id="provider-a", provider_fixture_id="fixture-a",
            canonical_fixture_id=None, request_started_at_utc=at,
            response_received_at_utc=at + timedelta(seconds=2),
            append_started_at_utc=at + timedelta(seconds=3),
            source_endpoint=ENDPOINT, http_status=200, raw_payload=b"same-body",
            result_state="completed", provenance=PROVENANCE,
        )
    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(write, range(16)))
    assert len(set(ids)) == 16
    assert len(ledger.attempts("provider-a", "fixture-a")) == 16



def test_v1_ledger_migrates_additive_clock_fields_without_inventing_legacy_values(tmp_path):
    path = tmp_path / "legacy-v1.sqlite"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE result_poll_attempts (
                poll_id TEXT PRIMARY KEY, idempotency_key TEXT UNIQUE,
                attempt_fingerprint TEXT, schema_version INTEGER NOT NULL,
                provider_id TEXT NOT NULL, provider_fixture_id TEXT NOT NULL,
                canonical_fixture_id TEXT, request_started_at_utc TEXT NOT NULL,
                response_received_at_utc TEXT, append_started_at_utc TEXT NOT NULL,
                transport_elapsed_seconds REAL, source_endpoint TEXT NOT NULL,
                http_status INTEGER, raw_payload_sha256 TEXT, raw_payload BLOB,
                result_state TEXT NOT NULL, provenance_json TEXT NOT NULL,
                collection_kind TEXT NOT NULL, error_code TEXT,
                UNIQUE(provider_id, provider_fixture_id, poll_id)
            );
            INSERT INTO result_poll_attempts VALUES (
                '2e4b8b35-5d30-4ad7-9a44-9bbfbc9c36b2', NULL, NULL, 1,
                'provider-a', 'fixture-legacy', NULL,
                '2026-12-20T08:00:00+00:00', '2026-12-20T08:00:02+00:00',
                '2026-12-20T08:00:03+00:00', 2.0, 'https://example.test/results',
                200, 'abc', X'7B7D', 'completed', '{}', 'prospective', NULL
            );
        """)
    ledger = ResultPollLedger(path)
    row = ledger.attempts("provider-a", "fixture-legacy")[0]
    assert row["clock_domain_id"] is None
    assert row["monotonic_received"] is None
    with sqlite3.connect(path) as db:
        version = db.execute("SELECT schema_version FROM result_poll_schema_meta").fetchone()[0]
    assert version == 2


def test_execute_result_poll_persists_clock_domain_and_monotonic_receipt(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    execute_result_poll(
        ledger, provider_id="provider-a", provider_fixture_id="fixture-clock",
        canonical_fixture_id=None, source_endpoint=ENDPOINT,
        transport=lambda: ResultPollResponse(200, b'{"status":"completed"}', "completed"),
        clock=clock_sequence(BASE, BASE + timedelta(seconds=2), BASE + timedelta(seconds=3)),
        provenance=PROVENANCE, monotonic_clock=clock_sequence(100.0, 102.0),
        clock_domain_id="host-boot-123:monotonic-v1",
    )
    row = ledger.attempts("provider-a", "fixture-clock")[0]
    assert row["clock_domain_id"] == "host-boot-123:monotonic-v1"
    assert row["monotonic_received"] == 102.0
    assert row["transport_elapsed_seconds"] == 2.0


def test_legacy_or_cross_domain_observations_are_ambiguous_not_utc_sorted(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    append(ledger, state="not_settled", minute=0)
    ledger.append(
        provider_id="provider-a", provider_fixture_id="fixture-a",
        canonical_fixture_id=None, request_started_at_utc=BASE + timedelta(minutes=1),
        response_received_at_utc=BASE + timedelta(minutes=1, seconds=2),
        append_started_at_utc=BASE + timedelta(minutes=1, seconds=3),
        source_endpoint=ENDPOINT, http_status=200, raw_payload=b"completed",
        result_state="completed", provenance=PROVENANCE,
        clock_domain_id="boot-b:monotonic", monotonic_received=62.0,
    )
    result = ledger.availability_interval("provider-a", "fixture-a")
    assert result.status == "ambiguous"
    assert result.last_not_settled_at_utc is None
    assert result.first_completed_at_utc is None
