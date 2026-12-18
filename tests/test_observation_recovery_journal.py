from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.observation_ledger import ObservationLedger


def capture(ledger, *, observed_at, payload=b'{"fixture":"f-1","status":"scheduled"}'):
    return ledger.append_observation(
        source_name="licensed-feed",
        source_record_id="f-1",
        observed_at_utc=observed_at,
        collector_version="collector/1",
        source_endpoint="https://feed.example.test/fixtures/f-1",
        raw_payload=payload,
        approval_reference="approval-7",
        rights_review_reference="rights-7",
        authorization_valid_from_utc=observed_at - timedelta(hours=1),
        authorization_valid_until_utc=observed_at + timedelta(days=1),
    )


def test_new_observation_is_durably_queued_and_survives_restart(tmp_path):
    path = tmp_path / "observations.sqlite"
    observed = datetime.now(timezone.utc)
    first = ObservationLedger(path)
    observation_id = capture(first, observed_at=observed)

    restarted = ObservationLedger(path)
    pending = restarted.pending_processing()
    assert len(pending) == 1
    assert pending[0]["observation_id"] == observation_id
    assert pending[0]["payload_sha256"]


def test_processing_acknowledgement_is_lease_fenced_and_append_only(tmp_path):
    path = tmp_path / "observations.sqlite"
    observed = datetime.now(timezone.utc)
    ledger = ObservationLedger(path)
    observation_id = capture(ledger, observed_at=observed)
    claim = ledger.claim_pending_processing(
        worker_id="worker-a", now_utc=observed, lease_seconds=60
    )[0]
    token = claim["lease_token"]

    assert ledger.mark_observation_processed(
        observation_id, "contract-abc", lease_token=token, processed_at_utc=observed
    ) is True
    assert ledger.mark_observation_processed(
        observation_id, "contract-abc", lease_token=token, processed_at_utc=observed
    ) is False
    assert ledger.pending_processing() == ()
    events = ledger.processing_events(observation_id)
    assert [event["event_type"] for event in events] == ["queued", "processed"]
    assert events[-1]["contract_id"] == "contract-abc"


def test_processed_observation_cannot_be_reassigned(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    observed = datetime.now(timezone.utc)
    observation_id = capture(ledger, observed_at=observed)
    claim = ledger.claim_pending_processing(
        worker_id="worker-a", now_utc=observed, lease_seconds=60
    )[0]
    assert ledger.mark_observation_processed(
        observation_id, "contract-abc", lease_token=claim["lease_token"],
        processed_at_utc=observed,
    )
    assert not ledger.mark_observation_processed(
        observation_id, "contract-other", lease_token=claim["lease_token"],
        processed_at_utc=observed,
    )
    assert ledger.processing_events(observation_id)[-1]["contract_id"] == "contract-abc"


def test_duplicate_capture_does_not_create_duplicate_recovery_events(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    observed = datetime.now(timezone.utc)
    first = capture(ledger, observed_at=observed)
    retry = capture(ledger, observed_at=observed)
    assert retry == first
    assert len(ledger.pending_processing()) == 1
    assert [event["event_type"] for event in ledger.processing_events(first)] == ["queued"]


def test_unknown_observation_cannot_be_acknowledged(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    assert ledger.mark_observation_processed(
        999, "contract-abc", lease_token="not-a-lease",
        processed_at_utc=datetime.now(timezone.utc),
    ) is False
