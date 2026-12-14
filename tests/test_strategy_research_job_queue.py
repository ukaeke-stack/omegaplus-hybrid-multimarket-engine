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


def test_concurrent_duplicate_enqueues_create_one_job_and_one_event(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    queue = make_queue(tmp_path)
    workers = 8
    start = Barrier(workers)

    def submit(_):
        start.wait()
        return queue.enqueue(
            "job-concurrent",
            "cycle:concurrent",
            {"cycle": "concurrent", "manifest": "frozen"},
            scheduled_at_utc=NOW,
            now_utc=NOW,
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(submit, range(workers)))

    assert {result["job_id"] for result in results} == {"job-concurrent"}
    assert {result["status"] for result in results} == {"queued"}
    assert len(queue.list_events("job-concurrent")) == 1
    assert queue.list_events("job-concurrent")[0]["event_type"] == "enqueued"


def test_expired_lease_guard_blocks_reclaim_when_execution_outcome_is_unknown(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-guarded", "key-guarded", {"kind": "approved"}, 
                  scheduled_at_utc=NOW, now_utc=NOW, max_attempts=3)
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)

    reclaimed = queue.claim_next(
        "worker-b",
        now_utc=NOW + timedelta(seconds=11),
        lease_seconds=10,
        expired_lease_guard=lambda expired_job: False,
    )

    assert reclaimed is None
    stored = queue.get_job("job-guarded")
    assert stored["status"] == "running"
    assert stored["lease_owner"] == "worker-a"
    assert stored["attempts"] == 1
    assert [event["event_type"] for event in queue.list_events("job-guarded")] == [
        "enqueued", "claimed"
    ]


def test_expired_lease_guard_can_allow_reclaim_after_external_review(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-reviewed", "key-reviewed", {"kind": "approved"},
                  scheduled_at_utc=NOW, now_utc=NOW, max_attempts=2)
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)

    reviewed_job_ids = []
    def reviewed_safe_to_retry(expired_job):
        reviewed_job_ids.append(expired_job["job_id"])
        return True

    reclaimed = queue.claim_next(
        "worker-b",
        now_utc=NOW + timedelta(seconds=11),
        lease_seconds=10,
        expired_lease_guard=reviewed_safe_to_retry,
    )

    assert reclaimed["job_id"] == "job-reviewed"
    assert reclaimed["lease_owner"] == "worker-b"
    assert reclaimed["attempts"] == 2
    assert reviewed_job_ids == ["job-reviewed"]


def test_approved_hypothesis_expired_lease_requires_registry_guard_even_for_direct_claim(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue(
        "job-approved", "key-approved",
        {"job_type": "approved_hypothesis_validation", "hypothesis_id": "hyp-1"},
        scheduled_at_utc=NOW, now_utc=NOW, max_attempts=3,
    )
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)

    # A direct queue caller that omits the registry guard must fail closed.
    reclaimed = queue.claim_next(
        "worker-b", now_utc=NOW + timedelta(seconds=11), lease_seconds=10,
    )

    assert reclaimed is None
    stored = queue.get_job("job-approved")
    assert stored["status"] == "running"
    assert stored["lease_owner"] == "worker-a"
    assert stored["attempts"] == 1


def test_approved_hypothesis_expired_lease_can_reclaim_with_registry_guard(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue(
        "job-approved", "key-approved",
        {"job_type": "approved_hypothesis_validation", "hypothesis_id": "hyp-1"},
        scheduled_at_utc=NOW, now_utc=NOW, max_attempts=2,
    )
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)

    reclaimed = queue.claim_next(
        "worker-b", now_utc=NOW + timedelta(seconds=11), lease_seconds=10,
        expired_lease_guard=lambda expired_job: expired_job["job_id"] == "job-approved",
    )

    assert reclaimed["lease_owner"] == "worker-b"
    assert reclaimed["attempts"] == 2
