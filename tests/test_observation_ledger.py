from datetime import datetime, timezone
import hashlib
import sqlite3

import pytest

from omegaplus_engine.data.observation_ledger import ObservationLedger

UTC = timezone.utc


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


def test_preserves_each_observed_version_and_payload_digest(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    first = append(ledger, observed="2026-12-16T10:00:00Z",
                   payload='{"status":"scheduled"}')
    second = append(ledger, observed="2026-12-16T10:05:00Z",
                    payload='{"status":"finished","score":"2-1"}', state="finished")

    events = ledger.observations_as_of(dt("2026-12-16T10:05:00Z"))
    assert [event["observation_id"] for event in events] == [first, second]
    assert events[1]["payload_sha256"] == hashlib.sha256(
        b'{"status":"finished","score":"2-1"}'
    ).hexdigest()
    assert events[0]["raw_payload"] != events[1]["raw_payload"]


def test_cutoff_never_exposes_future_observation(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    append(ledger, observed="2026-12-16T10:00:00Z", payload='{"status":"scheduled"}')
    append(ledger, observed="2026-12-16T10:05:00Z", payload='{"status":"finished"}')

    visible = ledger.latest_by_record_as_of(dt("2026-12-16T10:02:00Z"))
    assert len(visible) == 1
    assert visible[0]["result_state"] == "scheduled"


def test_identical_retry_is_idempotent(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    first = append(ledger, observed="2026-12-16T10:00:00Z", payload='{"status":"scheduled"}')
    retry = append(ledger, observed="2026-12-16T10:00:00Z", payload='{"status":"scheduled"}')
    assert retry == first
    assert len(ledger.observations_as_of(dt("2026-12-16T10:00:00Z"))) == 1


def test_update_and_delete_are_rejected(tmp_path):
    path = tmp_path / "observations.sqlite"
    ledger = ObservationLedger(path)
    append(ledger, observed="2026-12-16T10:00:00Z", payload='{"status":"scheduled"}')

    with sqlite3.connect(path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE provider_observations SET result_state='finished'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM provider_observations")


def test_rejects_naive_timestamp_and_non_https_endpoint(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    with pytest.raises(ValueError, match="timezone-aware"):
        ledger.append_observation(
            source_name="provider-x", source_record_id="42",
            observed_at_utc=datetime(2026, 12, 16, 10, 0),
            collector_version="collector/1.2",
            source_endpoint="https://api.example.test/42", raw_payload="x",
        )

    with pytest.raises(ValueError, match="HTTPS"):
        ledger.append_observation(
            source_name="provider-x", source_record_id="42",
            observed_at_utc=dt("2026-12-16T10:00:00Z"),
            collector_version="collector/1.2", source_endpoint="http://example.test/api",
            raw_payload="x",
        )


def test_empty_payload_is_rejected(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    with pytest.raises(ValueError, match="cannot be empty"):
        append(ledger, observed="2026-12-16T10:00:00Z", payload="")


def test_same_timestamp_conflicting_payloads_use_last_append_as_tiebreaker(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    append(ledger, observed="2026-12-16T10:00:00Z", payload='{"status":"scheduled"}')
    append(ledger, observed="2026-12-16T10:00:00Z", payload='{"status":"finished"}',
           state="finished")

    latest = ledger.latest_by_record_as_of(dt("2026-12-16T10:00:00Z"))
    assert len(latest) == 1
    assert latest[0]["result_state"] == "finished"
