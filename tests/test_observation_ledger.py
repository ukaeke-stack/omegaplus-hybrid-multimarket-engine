from datetime import datetime, timezone
import hashlib
import json
import sqlite3

import pytest

from omegaplus_engine.data.observation_ledger import ObservationLedger


def dt(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def append(ledger, *, observed, payload, state="scheduled"):
    return ledger.append_observation(
        source_name="provider-x",
        source_record_id="fixture-42",
        observed_at_utc=dt(observed),
        collector_version="collector/1.2",
        source_endpoint="https://api.example.test/fixtures/42",
        raw_payload=payload,
        provider_revision=observed,
        result_state=state,
        kickoff_at_utc=dt("2026-12-20T15:00:00Z"),
    )


def test_preserves_payload_digest_and_each_observed_version(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    first = append(ledger, observed="2026-12-16T10:00:00Z", payload='{"status":"scheduled"}')
    second = append(ledger, observed="2026-12-16T10:05:00Z",
                    payload='{"status":"finished","score":"2-1"}', state="finished")
    events = ledger.observations_as_of(dt("2026-12-16T10:05:00Z"))
    assert [event["observation_id"] for event in events] == [first, second]
    assert events[1]["payload_sha256"] == hashlib.sha256(
        b'{"status":"finished","score":"2-1"}'
    ).hexdigest()


def test_cutoff_uses_only_data_observed_by_that_time(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    append(ledger, observed="2026-12-16T10:00:00Z", payload='{"status":"scheduled"}')
    append(ledger, observed="2026-12-16T10:05:00Z", payload='{"status":"finished"}', state="finished")
    visible = ledger.latest_by_record_as_of(dt("2026-12-16T10:02:00Z"))
    assert len(visible) == 1 and visible[0]["result_state"] == "scheduled"


def test_identical_retry_is_idempotent(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    first = append(ledger, observed="2026-12-16T10:00:00Z", payload='{"status":"scheduled"}')
    retry = append(ledger, observed="2026-12-16T10:00:00Z", payload='{"status":"scheduled"}')
    assert retry == first


def test_ledger_is_append_only(tmp_path):
    path = tmp_path / "observations.sqlite"
    ledger = ObservationLedger(path)
    append(ledger, observed="2026-12-16T10:00:00Z", payload='{"status":"scheduled"}')
    with sqlite3.connect(path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE provider_observations SET result_state='finished'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM provider_observations")


def test_capture_keeps_safe_headers_but_never_authorization_headers(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    ledger.append_observation(
        source_name="provider-x", source_record_id="fixture-42",
        observed_at_utc=dt("2026-12-16T10:00:00Z"),
        collector_version="collector/1.2",
        source_endpoint="https://api.example.test/fixtures/42",
        raw_payload=b'{"status":"scheduled"}', response_status=200,
        response_headers={
            "Content-Type": "application/json", "ETag": '"revision-7"',
            "Last-Modified": "Tue, 16 Dec 2026 10:00:00 GMT",
            "Authorization": "Bearer must-not-be-stored",
        },
    )
    row = ledger.observations_as_of(dt("2026-12-16T10:00:00Z"))[0]
    assert row["response_status"] == 200
    assert json.loads(row["response_headers_json"]) == {
        "content-type": "application/json", "etag": '"revision-7"',
        "last-modified": "Tue, 16 Dec 2026 10:00:00 GMT",
    }


def test_authorization_provenance_is_required_as_a_complete_set(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    with pytest.raises(ValueError, match="rights_review_reference"):
        ledger.append_observation(
            source_name="provider-x", source_record_id="fixture-42",
            observed_at_utc=dt("2026-12-16T10:00:00Z"),
            collector_version="collector/1.2",
            source_endpoint="https://api.example.test/fixtures/42",
            raw_payload=b'{"status":"scheduled"}',
            approval_reference="approval-123",
        )


def test_rejects_naive_observation_timestamp_and_invalid_http_status(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    with pytest.raises(ValueError, match="timezone-aware"):
        ledger.append_observation(
            source_name="provider-x", source_record_id="fixture-42",
            observed_at_utc=datetime(2026, 12, 16, 10, 0),
            collector_version="collector/1.2",
            source_endpoint="https://api.example.test/fixtures/42",
            raw_payload="x",
        )
    with pytest.raises(ValueError, match="HTTP status"):
        ledger.append_observation(
            source_name="provider-x", source_record_id="fixture-42",
            observed_at_utc=dt("2026-12-16T10:00:00Z"),
            collector_version="collector/1.2",
            source_endpoint="https://api.example.test/fixtures/42",
            raw_payload="x", response_status=99,
        )
