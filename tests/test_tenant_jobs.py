from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import threading

import pytest

from omegaplus_engine.data.tenant_jobs import TenantJobQueueRouter, TenantJobWorker
from omegaplus_engine.data.tenant_storage import TenantStorageRouter


def _now():
    return datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)


def test_idempotency_is_account_scoped_and_payload_conflicts_rejected(tmp_path):
    router = TenantJobQueueRouter(tmp_path / "jobs")
    a = router.open_account("account-a")
    b = router.open_account("account-b")
    first = a.enqueue("same-key", "forecast", {"fixture": "f1"}, now=_now())
    replay = a.enqueue("same-key", "forecast", {"fixture": "f1"}, now=_now())
    other = b.enqueue("same-key", "forecast", {"fixture": "f2"}, now=_now())
    assert first.job_id == replay.job_id
    assert first.job_id != other.job_id
    with pytest.raises(ValueError, match="different job payload"):
        a.enqueue("same-key", "forecast", {"fixture": "different"}, now=_now())
    router.close()


def test_claim_is_atomic_across_two_connections(tmp_path):
    path = tmp_path / "jobs.sqlite3"
    first = __import__("omegaplus_engine.data.tenant_jobs", fromlist=["TenantJobQueue"]).TenantJobQueue(path, "acct")
    second = __import__("omegaplus_engine.data.tenant_jobs", fromlist=["TenantJobQueue"]).TenantJobQueue(path, "acct")
    first.enqueue("key", "forecast", {}, now=_now())
    barrier = threading.Barrier(2)

    def claim(queue, worker):
        barrier.wait()
        return queue.claim(worker_id=worker, now=_now())

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda args: claim(*args), [(first, "w1"), (second, "w2")]))
    assert sum(item is not None for item in results) == 1
    first.close()
    second.close()


def test_expired_lease_reclaimed_and_attempt_limit_enforced(tmp_path):
    queue = TenantJobQueueRouter(tmp_path / "jobs").open_account("acct")
    queue.enqueue("key", "forecast", {}, max_attempts=2, now=_now())
    first = queue.claim(worker_id="w1", lease_seconds=5, now=_now())
    second = queue.claim(worker_id="w2", lease_seconds=5, now=_now() + timedelta(seconds=6))
    assert first.attempts == 1
    assert second.attempts == 2
    final = queue.claim(worker_id="w3", lease_seconds=5, now=_now() + timedelta(seconds=12))
    assert final is None
    assert queue.get(first.job_id).state == "failed"


def test_failure_retries_with_backoff_then_terminal_failure(tmp_path):
    queue = TenantJobQueueRouter(tmp_path / "jobs").open_account("acct")
    queue.enqueue("key", "forecast", {}, max_attempts=2, now=_now())
    first = queue.claim(worker_id="w1", now=_now())
    retry = queue.fail(first.job_id, "temporary", lease_token=first.lease_token, retry_base_seconds=5, now=_now())
    assert retry.state == "queued"
    assert retry.next_attempt_at_utc == "2026-12-17T10:00:05.000000Z"
    assert queue.claim(worker_id="w2", now=_now() + timedelta(seconds=6)).attempts == 2
    last = queue.fail(first.job_id, "permanent", lease_token=queue.get(first.job_id).lease_token, now=_now() + timedelta(seconds=6))
    assert last.state == "failed"


def test_cross_account_job_lookup_and_execution_are_isolated(tmp_path):
    queues = TenantJobQueueRouter(tmp_path / "jobs")
    a = queues.open_account("a")
    b = queues.open_account("b")
    job = a.enqueue("key", "forecast", {}, now=_now())
    assert b.get(job.job_id) is None
    storage = TenantStorageRouter(tmp_path / "storage")
    seen = []
    worker = TenantJobWorker(queues, storage, {"forecast": lambda account, payload: seen.append(account.account_id)}, worker_id="w")
    assert worker.run_one("b", now=_now()) is None
    assert worker.run_one("a", now=_now()).state == "succeeded"
    assert seen == ["a"]
    assert storage.open_account("b").database_path != storage.open_account("a").database_path
    queues.close()
    storage.close()


def test_job_payload_must_be_bounded_finite_json_and_tokens_not_needed(tmp_path):
    queue = TenantJobQueueRouter(tmp_path / "jobs").open_account("acct")
    with pytest.raises(ValueError, match="finite JSON"):
        queue.enqueue("bad", "forecast", {"n": float("nan")}, now=_now())
    with pytest.raises(ValueError, match="65536"):
        queue.enqueue("large", "forecast", {"v": "x" * 70000}, now=_now())

 
def test_stale_worker_cannot_complete_or_fail_after_lease_reclaimed(tmp_path):
    queue = TenantJobQueueRouter(tmp_path / "jobs").open_account("acct")
    queue.enqueue("key", "forecast", {}, max_attempts=3, now=_now())
    old_claim = queue.claim(worker_id="old", lease_seconds=5, now=_now())
    new_claim = queue.claim(worker_id="new", lease_seconds=5, now=_now() + timedelta(seconds=6))
    assert old_claim.lease_token != new_claim.lease_token
    with pytest.raises(LookupError, match="running job not found"):
        queue.complete(old_claim.job_id, lease_token=old_claim.lease_token, now=_now() + timedelta(seconds=7))
    with pytest.raises(ValueError, match="lease is not owned"):
        queue.fail(old_claim.job_id, "late_failure", lease_token=old_claim.lease_token, now=_now() + timedelta(seconds=7))
    completed = queue.complete(new_claim.job_id, lease_token=new_claim.lease_token, now=_now() + timedelta(seconds=7))
    assert completed.state == "succeeded"
    assert completed.lease_token is None
