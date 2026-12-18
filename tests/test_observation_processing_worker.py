from datetime import datetime, timedelta, timezone

from omegaplus_engine.data.observation_ledger import (
    ObservationLedger,
    process_pending_observations,
)


def add_observation(ledger, now):
    return ledger.append_observation(
        source_name="approved-feed",
        source_record_id="fixture-100",
        observed_at_utc=now,
        collector_version="worker-test/1",
        source_endpoint="https://feed.example.test/fixtures/100",
        raw_payload=b'{"fixture_id":"fixture-100","status":"scheduled"}',
        approval_reference="approval:100",
        rights_review_reference="rights:100",
        authorization_valid_from_utc=now - timedelta(minutes=1),
        authorization_valid_until_utc=now + timedelta(days=1),
    )


def test_worker_processes_exact_captured_payload_and_acknowledges(tmp_path):
    now = datetime.now(timezone.utc)
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    observation_id = add_observation(ledger, now)
    seen = []

    def processor(observation):
        seen.append(observation)
        assert observation["raw_payload"] == b'{"fixture_id":"fixture-100","status":"scheduled"}'
        assert observation["source_record_id"] == "fixture-100"
        assert observation["approval_reference"] == "approval:100"
        return "canonical-contract-100"

    result = process_pending_observations(
        ledger, processor, worker_id="recovery-1", now_utc=now,
        clock=lambda: now + timedelta(seconds=1),
    )

    assert result.claimed == 1
    assert result.processed == 1
    assert result.failed == 0
    assert result.lease_lost == 0
    assert result.observation_ids == (observation_id,)
    assert ledger.pending_processing() == ()
    assert ledger.processing_events(observation_id)[-1]["contract_id"] == "canonical-contract-100"


def test_worker_failure_leaves_observation_pending_for_lease_recovery(tmp_path):
    now = datetime.now(timezone.utc)
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    observation_id = add_observation(ledger, now)

    def broken_processor(_observation):
        raise RuntimeError("private provider payload details must not be logged")

    first = process_pending_observations(
        ledger, broken_processor, worker_id="recovery-1", now_utc=now,
        lease_seconds=5, clock=lambda: now + timedelta(seconds=1),
    )
    assert first.failed == 1
    assert first.processed == 0
    assert ledger.pending_processing()[0]["observation_id"] == observation_id
    failure_events = ledger.processing_failure_events(observation_id)
    assert len(failure_events) == 1
    assert failure_events[0]["worker_id"] == "recovery-1"
    assert failure_events[0]["failure_code"] == "PROCESSOR_FAILURE"
    assert "private provider payload" not in str(failure_events)
    restarted = ObservationLedger(tmp_path / "observations.sqlite")
    assert restarted.processing_failure_events(observation_id) == failure_events

    second = process_pending_observations(
        ledger, lambda row: "canonical-contract-100",
        worker_id="recovery-2", now_utc=now + timedelta(seconds=6),
        lease_seconds=5, clock=lambda: now + timedelta(seconds=7),
    )
    assert second.processed == 1
    assert ledger.pending_processing() == ()
    events = ledger.processing_lease_events(observation_id)
    assert [event["event_type"] for event in events] == ["claimed", "reclaimed", "completed"]


def test_worker_does_not_acknowledge_after_lease_expiry(tmp_path):
    now = datetime.now(timezone.utc)
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    observation_id = add_observation(ledger, now)

    result = process_pending_observations(
        ledger, lambda _row: "canonical-contract-100",
        worker_id="slow-recovery", now_utc=now,
        lease_seconds=5, clock=lambda: now + timedelta(seconds=6),
    )

    assert result.claimed == 1
    assert result.processed == 0
    assert result.lease_lost == 1
    assert ledger.pending_processing()[0]["observation_id"] == observation_id


def test_worker_rejects_empty_contract_id_without_acknowledging(tmp_path):
    now = datetime.now(timezone.utc)
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    observation_id = add_observation(ledger, now)

    result = process_pending_observations(
        ledger, lambda _row: "  ",
        worker_id="recovery-1", now_utc=now,
        clock=lambda: now + timedelta(seconds=1),
    )

    assert result.failed == 1
    assert result.processed == 0
    assert ledger.pending_processing()[0]["observation_id"] == observation_id



def test_failure_audit_rejects_invalid_codes_even_on_direct_sql(tmp_path):
    import sqlite3
    import pytest

    now = datetime.now(timezone.utc)
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    observation_id = add_observation(ledger, now)

    for invalid in ("lowercase", "HAS-DASH", "VALID\\nINJECTED", "X" * 65):
        with pytest.raises(sqlite3.IntegrityError):
            with ledger._connect() as connection:
                connection.execute(
                    """INSERT INTO observation_processing_failure_events
                       (observation_id, worker_id, failure_code, event_at_utc)
                       VALUES (?, ?, ?, ?)""",
                    (observation_id, "worker", invalid, now.isoformat()),
                )


def test_failure_audit_rejects_update_and_delete(tmp_path):
    import sqlite3
    import pytest

    now = datetime.now(timezone.utc)
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    observation_id = add_observation(ledger, now)
    ledger.record_processing_failure(
        observation_id, worker_id="worker", failure_code="PROCESSOR_FAILURE",
        failed_at_utc=now,
    )
    event_id = ledger.processing_failure_events(observation_id)[0]["event_id"]

    with ledger._connect() as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE observation_processing_failure_events SET failure_code='OTHER' WHERE event_id=?",
                (event_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "DELETE FROM observation_processing_failure_events WHERE event_id=?",
                (event_id,),
            )
