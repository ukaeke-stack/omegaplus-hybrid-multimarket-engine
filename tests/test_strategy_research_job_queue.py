from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.research_job_queue import ResearchJobQueue

UTC = timezone.utc
NOW = datetime(2026, 12, 14, tzinfo=UTC)


def make_queue(tmp_path):
    return ResearchJobQueue(tmp_path / "jobs.sqlite3")


def test_enqueue_is_idempotent_and_rejects_payload_collision(tmp_path):
    queue = make_queue(tmp_path)
    first = queue.enqueue("job-1", "cycle:abc", {"cycle": "abc"},
                          scheduled_at_utc=NOW, now_utc=NOW)
    again = queue.enqueue("job-1", "cycle:abc", {"cycle": "abc"},
                          scheduled_at_utc=NOW, now_utc=NOW)
    assert first["job_id"] == again["job_id"]
    with pytest.raises(ValueError, match="idempotency key"):
        queue.enqueue("job-2", "cycle:abc", {"cycle": "different"},
                      scheduled_at_utc=NOW, now_utc=NOW)


def test_claim_is_atomic_and_only_one_worker_gets_due_job(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {"manifest": "frozen"},
                  scheduled_at_utc=NOW, now_utc=NOW)
    claimed = queue.claim_next("worker-a", now_utc=NOW)
    assert claimed["status"] == "running"
    assert claimed["attempts"] == 1
    assert queue.claim_next("worker-b", now_utc=NOW) is None


def test_future_jobs_are_not_claimed_early(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW + timedelta(minutes=5),
                  now_utc=NOW)
    assert queue.claim_next("worker-a", now_utc=NOW) is None


def test_failure_uses_retry_delay_then_becomes_terminal(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW,
                  max_attempts=2)
    queue.claim_next("worker-a", now_utc=NOW)
    retried = queue.fail("job-1", "worker-a", "temporary", now_utc=NOW,
                         retry_delay_seconds=30)
    assert retried["status"] == "queued"
    assert queue.claim_next("worker-b", now_utc=NOW + timedelta(seconds=29)) is None
    queue.claim_next("worker-b", now_utc=NOW + timedelta(seconds=30))
    failed = queue.fail("job-1", "worker-b", "permanent", now_utc=NOW + timedelta(seconds=30))
    assert failed["status"] == "failed"
    assert failed["attempts"] == 2


def test_expired_lease_is_reclaimed_and_attempt_budget_enforced(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW,
                  max_attempts=2)
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)
    reclaimed = queue.claim_next("worker-b", now_utc=NOW + timedelta(seconds=11), lease_seconds=10)
    assert reclaimed["lease_owner"] == "worker-b"
    assert reclaimed["attempts"] == 2
    assert queue.claim_next("worker-c", now_utc=NOW + timedelta(seconds=22)) is None
    assert queue.get_job("job-1")["status"] == "failed"


def test_expired_or_wrong_worker_cannot_complete(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)
    with pytest.raises(RuntimeError, match="active job lease owner"):
        queue.complete("job-1", "worker-b", now_utc=NOW)
    with pytest.raises(RuntimeError, match="expired"):
        queue.complete("job-1", "worker-a", now_utc=NOW + timedelta(seconds=10))


def test_events_are_append_only_audit_history(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW)
    queue.complete("job-1", "worker-a", now_utc=NOW, result={"rounds": 2})
    events = queue.list_events("job-1")
    assert [event["event_type"] for event in events] == ["enqueued", "claimed", "completed"]
    assert events[-1]["details"]["result"] == {"rounds": 2}


def test_memory_database_is_rejected_for_durable_queue():
    with pytest.raises(ValueError, match="file-backed"):
        ResearchJobQueue(":memory:")


def test_live_owner_can_renew_lease_and_event_is_audited(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)

    renewed_at = NOW + timedelta(seconds=5)
    renewed = queue.renew_lease(
        "job-1", "worker-a", now_utc=renewed_at, lease_seconds=30
    )
    assert renewed["lease_expires_utc"] == (renewed_at + timedelta(seconds=30)).isoformat()
    events = queue.list_events("job-1")
    assert events[-1]["event_type"] == "lease_renewed"
    assert events[-1]["worker_id"] == "worker-a"
    assert events[-1]["details"]["previous_lease_expires_utc"] == (
        NOW + timedelta(seconds=10)
    ).isoformat()


def test_wrong_or_expired_owner_cannot_renew_lease(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)

    with pytest.raises(RuntimeError, match="active job lease owner"):
        queue.renew_lease("job-1", "worker-b", now_utc=NOW + timedelta(seconds=1))
    with pytest.raises(RuntimeError, match="expired"):
        queue.renew_lease("job-1", "worker-a", now_utc=NOW + timedelta(seconds=10))


@pytest.mark.parametrize("lease_seconds", [0, 3601, True])
def test_lease_renewal_rejects_invalid_duration(tmp_path, lease_seconds):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW)
    with pytest.raises(ValueError, match="lease_seconds"):
        queue.renew_lease(
            "job-1", "worker-a", now_utc=NOW, lease_seconds=lease_seconds
        )


def test_early_renewal_never_shortens_existing_lease_or_adds_false_event(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)

    original_expiry = (NOW + timedelta(seconds=10)).isoformat()
    unchanged = queue.renew_lease(
        "job-1", "worker-a", now_utc=NOW + timedelta(seconds=1), lease_seconds=2
    )
    assert unchanged["lease_expires_utc"] == original_expiry
    assert [event["event_type"] for event in queue.list_events("job-1")] == [
        "enqueued", "claimed"
    ]

    extended_at = NOW + timedelta(seconds=2)
    extended = queue.renew_lease(
        "job-1", "worker-a", now_utc=extended_at, lease_seconds=20
    )
    assert extended["lease_expires_utc"] == (
        extended_at + timedelta(seconds=20)
    ).isoformat()
    assert queue.list_events("job-1")[-1]["event_type"] == "lease_renewed"
