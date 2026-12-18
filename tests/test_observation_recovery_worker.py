from datetime import datetime, timedelta, timezone

from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.markets.observation_recovery import process_pending_observations


def add_observation(ledger, observed):
    return ledger.append_observation(
        source_name="licensed-feed",
        source_record_id="fixture-1",
        observed_at_utc=observed,
        collector_version="collector/1",
        source_endpoint="https://feed.example.test/fixtures/1",
        raw_payload=b'{"fixture":"fixture-1"}',
        approval_reference="approval-1",
        rights_review_reference="rights-1",
        authorization_valid_from_utc=observed - timedelta(hours=1),
        authorization_valid_until_utc=observed + timedelta(days=1),
    )


def test_worker_persists_contract_then_acknowledges_observation(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    now = datetime.now(timezone.utc)
    observation_id = add_observation(ledger, now)
    seen = []

    def processor(row):
        seen.append(row["raw_payload"])
        return "market_contract_1"

    result = process_pending_observations(
        ledger, processor, worker_id="worker-a", clock=lambda: now
    )
    assert result.claimed == 1
    assert result.processed == (observation_id,)
    assert result.failed == ()
    assert result.lease_lost == ()
    assert seen == [b'{"fixture":"fixture-1"}']
    assert ledger.pending_processing() == ()


def test_failed_processor_leaves_observation_for_expired_lease_retry(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    now = datetime.now(timezone.utc)
    observation_id = add_observation(ledger, now)

    def fail(_row):
        raise TimeoutError("temporary downstream failure")

    failed = process_pending_observations(
        ledger, fail, worker_id="worker-a", clock=lambda: now, lease_seconds=10
    )
    assert failed.failed == ((observation_id, "TimeoutError"),)
    assert ledger.pending_processing()[0]["observation_id"] == observation_id

    retry_at = now + timedelta(seconds=11)
    retried = process_pending_observations(
        ledger, lambda _row: "market_contract_1",
        worker_id="worker-b", clock=lambda: retry_at, lease_seconds=10,
    )
    assert retried.processed == (observation_id,)
    assert [event["event_type"] for event in ledger.processing_lease_events(observation_id)] == [
        "claimed", "reclaimed", "completed"
    ]


def test_crash_after_registry_write_is_safe_when_processor_is_idempotent(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    now = datetime.now(timezone.utc)
    observation_id = add_observation(ledger, now)
    durable_registry = set()
    attempts = 0

    def processor(_row):
        nonlocal attempts
        attempts += 1
        durable_registry.add("market_contract_1")
        if attempts == 1:
            # Simulates process failure after durable registry commit but before
            # the observation ledger acknowledgement.
            raise RuntimeError("simulated crash boundary")
        return "market_contract_1"

    first = process_pending_observations(
        ledger, processor, worker_id="worker-a", clock=lambda: now, lease_seconds=5
    )
    assert first.failed == ((observation_id, "RuntimeError"),)
    retry_at = now + timedelta(seconds=6)
    second = process_pending_observations(
        ledger, processor, worker_id="worker-b", clock=lambda: retry_at, lease_seconds=5
    )
    assert second.processed == (observation_id,)
    assert attempts == 2
    assert durable_registry == {"market_contract_1"}


def test_worker_cannot_acknowledge_after_its_lease_expires(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    now = datetime.now(timezone.utc)
    observation_id = add_observation(ledger, now)
    samples = iter((now, now + timedelta(seconds=11)))

    result = process_pending_observations(
        ledger, lambda _row: "market_contract_1",
        worker_id="slow-worker", clock=lambda: next(samples), lease_seconds=10,
    )
    assert result.lease_lost == (observation_id,)
    assert ledger.pending_processing()[0]["observation_id"] == observation_id
