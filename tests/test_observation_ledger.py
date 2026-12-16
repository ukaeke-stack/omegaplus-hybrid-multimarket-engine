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


def test_preserves_http_status_and_only_safe_response_headers(tmp_path):
    import json

    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    ledger.append_observation(
        source_name="provider-x",
        source_record_id="fixture-42",
        observed_at_utc=dt("2026-12-16T10:00:00Z"),
        collector_version="collector/1.2",
        source_endpoint="https://api.example.test/fixtures/42",
        raw_payload=b'{"status":"scheduled"}',
        response_status=200,
        response_headers={
            "Content-Type": "application/json",
            "ETag": '"revision-7"',
            "Last-Modified": "Tue, 16 Dec 2026 10:00:00 GMT",
            "Authorization": "Bearer must-not-be-stored",
        },
    )
    row = ledger.observations_as_of(dt("2026-12-16T10:00:00Z"))[0]
    headers = json.loads(row["response_headers_json"])
    assert row["response_status"] == 200
    assert headers == {
        "content-type": "application/json",
        "etag": '"revision-7"',
        "last-modified": "Tue, 16 Dec 2026 10:00:00 GMT",
    }
    assert "Authorization" not in row["response_headers_json"]


def test_rejects_invalid_http_status_and_multiline_header(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    common = dict(
        source_name="provider-x",
        source_record_id="fixture-42",
        observed_at_utc=dt("2026-12-16T10:00:00Z"),
        collector_version="collector/1.2",
        source_endpoint="https://api.example.test/fixtures/42",
        raw_payload=b'{"status":"scheduled"}',
    )
    with pytest.raises(ValueError, match="HTTP status"):
        ledger.append_observation(**common, response_status=99)
    with pytest.raises(ValueError, match="single-line"):
        ledger.append_observation(**common, response_headers={"ETag": "one\ntwo"})


def test_migrates_existing_ledger_schema_without_losing_rows(tmp_path):
    path = tmp_path / "legacy.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute(
            """
            CREATE TABLE provider_observations (
                observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_name TEXT NOT NULL,
                source_record_id TEXT NOT NULL,
                observed_at_utc TEXT NOT NULL,
                collector_version TEXT NOT NULL,
                source_endpoint TEXT NOT NULL,
                provider_revision TEXT,
                result_state TEXT,
                kickoff_at_utc TEXT,
                payload_sha256 TEXT NOT NULL,
                raw_payload BLOB NOT NULL,
                UNIQUE (source_name, source_record_id, observed_at_utc, payload_sha256)
            )
            """
        )
        connection.execute(
            """
            INSERT INTO provider_observations (
                source_name, source_record_id, observed_at_utc, collector_version,
                source_endpoint, payload_sha256, raw_payload
            ) VALUES ('provider-x', 'fixture-1', '2026-12-16T10:00:00+00:00',
                      'collector/1.0', 'https://api.example.test/1', 'abc', X'7B7D')
            """
        )
    ledger = ObservationLedger(path)
    row = ledger.observations_as_of(dt("2026-12-16T10:00:00Z"))[0]
    assert row["raw_payload"] == b"{}"
    assert row["response_status"] is None
    assert row["response_headers_json"] == "{}"


def test_snapshot_uses_latest_observation_time_not_latest_insert_order(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    append(ledger, observed="2026-12-16T10:05:00Z", payload='{"status":"finished"}',
           state="finished")
    # A delayed/replayed older event is inserted later but must not replace the
    # newer state at a cutoff that includes both observations.
    append(ledger, observed="2026-12-16T10:00:00Z", payload='{"status":"scheduled"}')

    latest = ledger.latest_by_record_as_of(dt("2026-12-16T10:06:00Z"))
    assert len(latest) == 1
    assert latest[0]["result_state"] == "finished"
    assert latest[0]["observed_at_utc"] == "2026-12-16T10:05:00+00:00"



def test_authorization_provenance_is_persisted_with_observation(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    observation_id = ledger.append_observation(
        source_name="provider-x",
        source_record_id="fixture-99",
        observed_at_utc=dt("2026-12-16T10:00:00Z"),
        collector_version="collector/1.2",
        source_endpoint="https://api.example.test/fixtures/99",
        raw_payload=b'{"status":"scheduled"}',
        approval_reference="approval-2026-99",
        rights_review_reference="rights-2026-99",
        authorization_valid_from_utc=dt("2026-12-01T00:00:00Z"),
        authorization_valid_until_utc=dt("2027-01-01T00:00:00Z"),
    )
    row = ledger.observations_as_of(dt("2026-12-16T10:00:00Z"))[0]
    assert row["observation_id"] == observation_id
    assert row["approval_reference"] == "approval-2026-99"
    assert row["rights_review_reference"] == "rights-2026-99"
    assert row["authorization_valid_from_utc"] == "2026-12-01T00:00:00+00:00"
    assert row["authorization_valid_until_utc"] == "2027-01-01T00:00:00+00:00"


def test_authorization_provenance_must_be_complete_and_bounded(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    common = dict(
        source_name="provider-x",
        source_record_id="fixture-99",
        observed_at_utc=dt("2026-12-16T10:00:00Z"),
        collector_version="collector/1.2",
        source_endpoint="https://api.example.test/fixtures/99",
        raw_payload=b'{"status":"scheduled"}',
    )
    with pytest.raises(ValueError, match="approval_reference"):
        ledger.append_observation(
            **common,
            rights_review_reference="rights-2026-99",
            authorization_valid_from_utc=dt("2026-12-01T00:00:00Z"),
            authorization_valid_until_utc=dt("2027-01-01T00:00:00Z"),
        )
    with pytest.raises(ValueError, match="later than"):
        ledger.append_observation(
            **common,
            approval_reference="approval-2026-99",
            rights_review_reference="rights-2026-99",
            authorization_valid_from_utc=dt("2026-12-01T00:00:00Z"),
            authorization_valid_until_utc=dt("2026-12-01T00:00:00Z"),
        )


def test_identical_retry_rejects_conflicting_authorization_provenance(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    common = dict(
        source_name="provider-x",
        source_record_id="fixture-99",
        observed_at_utc=dt("2026-12-16T10:00:00Z"),
        collector_version="collector/1.2",
        source_endpoint="https://api.example.test/fixtures/99",
        raw_payload=b'{"status":"scheduled"}',
        rights_review_reference="rights-2026-99",
        authorization_valid_from_utc=dt("2026-12-01T00:00:00Z"),
        authorization_valid_until_utc=dt("2027-01-01T00:00:00Z"),
    )
    first = ledger.append_observation(**common, approval_reference="approval-A")
    retry = ledger.append_observation(**common, approval_reference="approval-A")
    assert retry == first
    with pytest.raises(ValueError, match="conflicts"):
        ledger.append_observation(**common, approval_reference="approval-B")
    assert len(ledger.observations_as_of(dt("2026-12-16T10:00:00Z"))) == 1


def test_migration_adds_authorization_columns_without_changing_legacy_rows(tmp_path):
    path = tmp_path / "legacy.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute(
            """
            CREATE TABLE provider_observations (
                observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_name TEXT NOT NULL,
                source_record_id TEXT NOT NULL,
                observed_at_utc TEXT NOT NULL,
                collector_version TEXT NOT NULL,
                source_endpoint TEXT NOT NULL,
                provider_revision TEXT,
                result_state TEXT,
                kickoff_at_utc TEXT,
                payload_sha256 TEXT NOT NULL,
                raw_payload BLOB NOT NULL,
                UNIQUE (source_name, source_record_id, observed_at_utc, payload_sha256)
            )
            """
        )
        connection.execute(
            """
            INSERT INTO provider_observations (
                source_name, source_record_id, observed_at_utc, collector_version,
                source_endpoint, payload_sha256, raw_payload
            ) VALUES ('provider-x', 'legacy-1', '2026-12-16T10:00:00+00:00',
                      'collector/1.0', 'https://api.example.test/1', 'abc', X'7B7D')
            """
        )
    ledger = ObservationLedger(path)
    row = ledger.observations_as_of(dt("2026-12-16T10:00:00Z"))[0]
    assert row["observation_id"] == 1
    assert row["raw_payload"] == b"{}"
    assert row["approval_reference"] is None
    assert row["rights_review_reference"] is None
    assert row["authorization_valid_from_utc"] is None
    assert row["authorization_valid_until_utc"] is None
