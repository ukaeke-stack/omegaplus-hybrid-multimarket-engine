from datetime import datetime, timedelta, timezone

from omegaplus_engine.data.observation_ledger import ObservationLedger


NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def _ledger_with_observation(path):
    ledger = ObservationLedger(path)
    observation_id = ledger.append_observation(
        source_name="approved-feed",
        source_record_id="fixture-101",
        observed_at_utc=NOW,
        collector_version="collector-1",
        source_endpoint="https://feed.example.test/fixtures/101",
        raw_payload=b'{"fixture":"101","status":"scheduled"}',
    )
    return ledger, observation_id


def test_processing_claim_is_exclusive_and_survives_restart(tmp_path):
    path = tmp_path / "observations.sqlite"
    ledger, observation_id = _ledger_with_observation(path)

    first = ledger.claim_pending_processing(worker_id="worker-a", now_utc=NOW)
    assert [item["observation_id"] for item in first] == [observation_id]
    assert first[0]["raw_payload"] == b'{"fixture":"101","status":"scheduled"}'
    assert ledger.claim_pending_processing(worker_id="worker-b", now_utc=NOW) == ()

    restarted = ObservationLedger(path)
    reclaimed = restarted.claim_pending_processing(
        worker_id="worker-b", now_utc=NOW + timedelta(seconds=121)
    )
    assert len(reclaimed) == 1
    assert reclaimed[0]["lease_token"] != first[0]["lease_token"]
    assert reclaimed[0]["lease_owner"] == "worker-b"

    assert not restarted.complete_processing_claim(
        observation_id, "contract-101", lease_token=first[0]["lease_token"],
        processed_at_utc=NOW + timedelta(seconds=122),
    )
    assert restarted.complete_processing_claim(
        observation_id, "contract-101", lease_token=reclaimed[0]["lease_token"],
        processed_at_utc=NOW + timedelta(seconds=123),
    )
    assert restarted.pending_processing() == ()
    assert [event["event_type"] for event in restarted.processing_lease_events(observation_id)] == [
        "claimed", "reclaimed", "completed"
    ]


def test_processing_claim_cannot_be_reclaimed_before_expiry(tmp_path):
    ledger, _ = _ledger_with_observation(tmp_path / "observations.sqlite")
    first = ledger.claim_pending_processing(worker_id="worker-a", now_utc=NOW, lease_seconds=60)
    assert len(first) == 1
    assert ledger.claim_pending_processing(
        worker_id="worker-b", now_utc=NOW + timedelta(seconds=59)
    ) == ()


def test_completed_observation_cannot_be_claimed_again(tmp_path):
    ledger, observation_id = _ledger_with_observation(tmp_path / "observations.sqlite")
    claim = ledger.claim_pending_processing(worker_id="worker-a", now_utc=NOW)[0]
    assert ledger.complete_processing_claim(
        observation_id, "contract-101", lease_token=claim["lease_token"],
        processed_at_utc=NOW + timedelta(seconds=1),
    )
    assert ledger.claim_pending_processing(
        worker_id="worker-b", now_utc=NOW + timedelta(days=1)
    ) == ()


def test_expired_worker_cannot_complete_even_before_another_worker_reclaims(tmp_path):
    ledger, observation_id = _ledger_with_observation(tmp_path / "observations.sqlite")
    claim = ledger.claim_pending_processing(
        worker_id="worker-a", now_utc=NOW, lease_seconds=30
    )[0]
    assert not ledger.complete_processing_claim(
        observation_id, "contract-101", lease_token=claim["lease_token"],
        processed_at_utc=NOW + timedelta(seconds=31),
    )
    reclaimed = ledger.claim_pending_processing(
        worker_id="worker-b", now_utc=NOW + timedelta(seconds=31)
    )
    assert len(reclaimed) == 1
