from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.data.prospective_observation_capture import (
    ProspectiveObservation,
    ProspectiveObservationStore,
)

UTC = timezone.utc
RECEIVED = datetime(2026, 12, 15, 15, 0, tzinfo=UTC)
PERSISTED = RECEIVED + timedelta(milliseconds=20)


def observation(**overrides):
    values = dict(
        observation_id="obs-1",
        provider="provider-test",
        provider_event_id="fixture-42",
        raw_payload=b'{"status":"finished","score":{"home":2,"away":1}}',
        collector_received_at_utc=RECEIVED,
        collector_persisted_at_utc=PERSISTED,
        classification="confirmed_result_observation",
        endpoint_or_channel="/fixtures/changed",
        response_status="200",
        provider_event_time=RECEIVED - timedelta(seconds=3),
        raw_status="finished",
        raw_score={"home": 2, "away": 1},
        cursor_or_sequence="cursor-17",
        parser_version="parser-0",
        source_schema_version="provider-v1",
        coverage_mode="polling",
        licence_status="unreviewed",
        metadata={"test": True},
    )
    values.update(overrides)
    return ProspectiveObservation(**values)


def test_append_persists_raw_bytes_and_separate_timestamps(tmp_path):
    store = ProspectiveObservationStore(tmp_path / "capture.db", tmp_path / "raw")
    row = store.append(observation())
    assert row["provider_event_time"] == "2026-12-15T14:59:57Z"
    assert row["collector_received_at_utc"] == "2026-12-15T15:00:00Z"
    assert row["collector_persisted_at_utc"] == "2026-12-15T15:00:00.020000Z"
    assert row["raw_payload_bytes"] == len(observation().raw_payload)
    assert row["raw_sha256"]
    assert row["classification"] == "confirmed_result_observation"
    assert open(row["raw_payload_ref"], "rb").read() == observation().raw_payload
    assert len(store.observations()) == 1


def test_duplicate_observation_id_is_rejected_without_overwrite(tmp_path):
    store = ProspectiveObservationStore(tmp_path / "capture.db", tmp_path / "raw")
    store.append(observation())
    with pytest.raises(ValueError, match="already exists"):
        store.append(observation(raw_payload=b"different"))
    assert len(store.observations()) == 1


def test_sqlite_triggers_prevent_update_and_delete(tmp_path):
    database = tmp_path / "capture.db"
    store = ProspectiveObservationStore(database, tmp_path / "raw")
    store.append(observation())
    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE capture_observations SET raw_status='changed'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM capture_observations")


def test_coverage_gaps_are_first_class_append_only_events(tmp_path):
    store = ProspectiveObservationStore(tmp_path / "capture.db", tmp_path / "raw")
    event_id = store.record_coverage_event(
        "poll_failure", RECEIVED, {"reason": "timeout", "cursor": "cursor-17"}
    )
    assert event_id == 1
    assert store.coverage_events()[0]["event_type"] == "poll_failure"


def test_capture_rejects_naive_or_reversed_timestamps():
    with pytest.raises(ValueError, match="timezone-aware"):
        observation(collector_received_at_utc=datetime(2026, 12, 15, 15, 0))
    with pytest.raises(ValueError, match="cannot precede"):
        observation(collector_persisted_at_utc=RECEIVED - timedelta(seconds=1))


def test_capture_rejects_empty_payload_and_unknown_classification():
    with pytest.raises(ValueError, match="non-empty bytes"):
        observation(raw_payload=b"")
    with pytest.raises(ValueError, match="unsupported observation classification"):
        observation(classification="strict_eligible")


def test_historical_snapshot_is_stored_as_observation_not_publication_claim(tmp_path):
    store = ProspectiveObservationStore(tmp_path / "capture.db", tmp_path / "raw")
    row = store.append(observation(
        classification="historical_snapshot",
        provider_event_time=None,
        retrieved_at_utc=RECEIVED,
        raw_status="finished",
    ))
    assert row["classification"] == "historical_snapshot"
    assert row["provider_event_time"] is None
    assert row["retrieved_at_utc"] == "2026-12-15T15:00:00Z"
    assert "result_available_at_utc" not in row


def test_existing_content_addressed_artifact_is_verified_before_reuse(tmp_path):
    store = ProspectiveObservationStore(tmp_path / "capture.db", tmp_path / "raw")
    first = store.append(observation())
    artifact = __import__("pathlib").Path(first["raw_payload_ref"])
    artifact.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="corruption"):
        store.append(observation(observation_id="obs-2"))
    assert len(store.observations()) == 1


def test_identical_payloads_share_one_verified_content_address(tmp_path):
    store = ProspectiveObservationStore(tmp_path / "capture.db", tmp_path / "raw")
    first = store.append(observation())
    second = store.append(observation(observation_id="obs-2"))
    assert first["raw_payload_ref"] == second["raw_payload_ref"]
    assert first["raw_sha256"] == second["raw_sha256"]


def test_timestamp_order_uses_utc_instants_not_local_wall_clock():
    received = datetime.fromisoformat("2026-12-15T16:00:00+01:00")
    persisted = datetime.fromisoformat("2026-12-15T15:00:01+00:00")
    item = observation(
        collector_received_at_utc=received,
        collector_persisted_at_utc=persisted,
    )
    assert item.collector_persisted_at_utc > item.collector_received_at_utc


def test_coverage_events_are_append_only(tmp_path):
    database = tmp_path / "capture.db"
    store = ProspectiveObservationStore(database, tmp_path / "raw")
    store.record_coverage_event("poll_failure", RECEIVED, {"reason": "timeout"})
    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE capture_events SET event_type='success'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM capture_events")


from omegaplus_engine.data.prospective_observation_chain_audit import (
    audit_observation_chains,
)


def test_chain_audit_reports_missing_predecessor_without_mutation(tmp_path):
    store = ProspectiveObservationStore(tmp_path / "capture.db", tmp_path / "raw")
    store.append(observation(previous_observation_id="not-captured"))
    before = store.observations()
    findings = audit_observation_chains(store)
    assert findings == [{
        "code": "missing_predecessor",
        "observation_id": "obs-1",
        "predecessor_observation_id": "not-captured",
    }]
    assert store.observations() == before


def test_chain_audit_checks_identity_and_order(tmp_path):
    store = ProspectiveObservationStore(tmp_path / "capture.db", tmp_path / "raw")
    store.append(observation(observation_id="obs-parent"))
    store.append(observation(
        observation_id="obs-child",
        provider_event_id="different-event",
        previous_observation_id="obs-parent",
    ))
    codes = {item["code"] for item in audit_observation_chains(store)}
    assert codes == {"predecessor_identity_mismatch", "predecessor_not_earlier"}


def test_chain_audit_detects_cycles(tmp_path):
    store = ProspectiveObservationStore(tmp_path / "capture.db", tmp_path / "raw")
    store.append(observation(
        observation_id="obs-a",
        previous_observation_id="obs-b",
    ))
    store.append(observation(
        observation_id="obs-b",
        previous_observation_id="obs-a",
        collector_received_at_utc=RECEIVED + timedelta(seconds=1),
        collector_persisted_at_utc=PERSISTED + timedelta(seconds=1),
    ))
    findings = audit_observation_chains(store)
    assert any(item["code"] == "predecessor_cycle" for item in findings)
