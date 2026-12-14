from datetime import datetime, timedelta, timezone
import pytest
from omegaplus_engine.strategy.research_job_queue import ResearchJobQueue
from omegaplus_engine.strategy.research_job_worker import run_research_job_batch

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)
SAFE_RESULT = {"rounds_completed": 1, "promotion_eligible": False,
               "deployment_authorized": False, "production_model_changed": False}

def queue_with_jobs(tmp_path, count=2):
    queue = ResearchJobQueue(tmp_path / "worker.sqlite3")
    for index in range(count):
        queue.enqueue(f"job-{index}", f"key-{index}", {"cycle": f"cycle-{index}"},
                      scheduled_at_utc=NOW, now_utc=NOW)
    return queue

def test_worker_executes_only_bounded_number_and_completes_research_only_jobs(tmp_path):
    queue = queue_with_jobs(tmp_path, count=3)
    seen = []
    def executor(payload):
        seen.append(payload["cycle"])
        return SAFE_RESULT
    result = run_research_job_batch(queue, "worker-a", executor, now_utc=NOW, max_jobs=2)
    assert result["jobs_claimed"] == 2
    assert result["jobs_completed"] == [{"job_id": "job-0", "status": "completed"},
                                         {"job_id": "job-1", "status": "completed"}]
    assert seen == ["cycle-0", "cycle-1"]
    assert queue.get_job("job-2")["status"] == "queued"
    assert result["production_model_changed"] is False

def test_worker_rejects_executor_result_that_claims_authority(tmp_path):
    queue = queue_with_jobs(tmp_path, count=1)
    result = run_research_job_batch(queue, "worker-a",
        lambda payload: {**SAFE_RESULT, "promotion_eligible": True},
        now_utc=NOW, max_jobs=1, retry_delay_seconds=0)
    assert result["jobs_failed_or_requeued"][0]["status"] == "queued"
    assert queue.get_job("job-0")["status"] == "queued"

def test_worker_records_executor_exceptions_and_retries(tmp_path):
    queue = queue_with_jobs(tmp_path, count=1)
    def broken(payload):
        raise RuntimeError("temporary source failure")
    result = run_research_job_batch(queue, "worker-a", broken, now_utc=NOW, max_jobs=1)
    assert result["jobs_failed_or_requeued"][0]["status"] == "queued"
    assert "temporary source failure" in queue.get_job("job-0")["last_error"]

def test_worker_does_not_claim_when_no_due_jobs(tmp_path):
    queue = queue_with_jobs(tmp_path, count=0)
    result = run_research_job_batch(queue, "worker-a", lambda payload: SAFE_RESULT, now_utc=NOW)
    assert result["jobs_claimed"] == 0

@pytest.mark.parametrize("max_jobs", [0, 11, True])
def test_worker_rejects_unbounded_batch_sizes(tmp_path, max_jobs):
    queue = queue_with_jobs(tmp_path, count=0)
    with pytest.raises(ValueError, match="max_jobs"):
        run_research_job_batch(queue, "worker-a", lambda payload: SAFE_RESULT,
                               now_utc=NOW, max_jobs=max_jobs)


def test_worker_reports_failure_when_expired_lease_prevents_retry_recording(tmp_path, monkeypatch):
    queue = queue_with_jobs(tmp_path, count=1)

    def fail_with_expired_lease(*args, **kwargs):
        raise RuntimeError("job lease has expired")

    monkeypatch.setattr(queue, "fail", fail_with_expired_lease)

    def broken(payload):
        raise RuntimeError("research executor timed out")

    result = run_research_job_batch(queue, "worker-a", broken, now_utc=NOW, max_jobs=1)

    failure = result["jobs_lease_lost"][0]
    assert failure["status"] == "running"
    assert failure["failure_recorded"] is False
    assert failure["error"] == "research executor timed out"
    assert failure["failure_recording_error"] == "job lease has expired"
    assert queue.get_job("job-0")["status"] == "running"
    assert result["jobs_claimed"] == 1


def test_worker_uses_fresh_time_after_executor_before_completion(tmp_path):
    queue = queue_with_jobs(tmp_path, count=1)
    times = iter([NOW, NOW + timedelta(seconds=30)])
    result = run_research_job_batch(
        queue, "worker-a", lambda payload: SAFE_RESULT,
        now_utc=NOW, lease_seconds=60, clock=lambda: next(times),
    )
    assert result["jobs_completed"] == [{"job_id": "job-0", "status": "completed"}]


def test_worker_leaves_expired_lease_for_recovery_instead_of_stale_completion(tmp_path):
    queue = queue_with_jobs(tmp_path, count=1)
    times = iter([NOW, NOW + timedelta(seconds=61), NOW + timedelta(seconds=61)])
    result = run_research_job_batch(
        queue, "worker-a", lambda payload: SAFE_RESULT,
        now_utc=NOW, lease_seconds=60, clock=lambda: next(times),
    )
    assert result["jobs_completed"] == []
    assert result["jobs_failed_or_requeued"] == []
    assert result["jobs_lease_lost"][0]["job_id"] == "job-0"
    assert result["jobs_lease_lost"][0]["failure_recorded"] is False
    assert queue.get_job("job-0")["status"] == "running"
    recovered = queue.claim_next("worker-b", now_utc=NOW + timedelta(seconds=62))
    assert recovered["job_id"] == "job-0"
    assert recovered["attempts"] == 2


def test_worker_reports_storage_failure_separately_from_executor_failure(tmp_path, monkeypatch):
    queue = queue_with_jobs(tmp_path, count=1)

    def storage_failure(*args, **kwargs):
        raise OSError("sqlite disk unavailable")

    monkeypatch.setattr(queue, "fail", storage_failure)

    def broken(payload):
        raise RuntimeError("research executor failed")

    result = run_research_job_batch(queue, "worker-a", broken, now_utc=NOW)
    failure = result["jobs_failed_or_requeued"][0]
    assert failure["failure_recorded"] is False
    assert failure["error"] == "research executor failed"
    assert failure["failure_recording_error"] == "sqlite disk unavailable"
    assert failure["status"] == "running"


def test_worker_automatically_renews_long_running_job_lease(tmp_path):
    import time
    from datetime import datetime, timezone

    queue = queue_with_jobs(tmp_path, count=1)
    start = datetime.now(timezone.utc)
    def slow_executor(payload):
        time.sleep(1.2)
        return SAFE_RESULT

    result = run_research_job_batch(
        queue, "worker-a", slow_executor, now_utc=start,
        lease_seconds=2, heartbeat_interval_seconds=1,
    )
    assert result["jobs_completed"] == [{"job_id": "job-0", "status": "completed"}]
    renewals = [event for event in queue.list_events("job-0")
                if event["event_type"] == "lease_renewed"]
    assert len(renewals) >= 1
    completed = [event for event in queue.list_events("job-0")
                  if event["event_type"] == "completed"]
    assert len(completed) == 1
    assert completed[0]["occurred_at_utc"] >= renewals[-1]["occurred_at_utc"]


def test_worker_does_not_complete_after_heartbeat_failure(tmp_path, monkeypatch):
    import time
    from datetime import datetime, timezone

    queue = queue_with_jobs(tmp_path, count=1)
    def heartbeat_failure(*args, **kwargs):
        raise RuntimeError("lease owner changed")
    monkeypatch.setattr(queue, "renew_lease", heartbeat_failure)

    def slow_executor(payload):
        time.sleep(1.2)
        return SAFE_RESULT

    result = run_research_job_batch(
        queue, "worker-a", slow_executor, now_utc=datetime.now(timezone.utc),
        lease_seconds=2, heartbeat_interval_seconds=1,
    )
    assert result["jobs_completed"] == []
    assert result["jobs_lease_lost"][0]["failure_recorded"] is False
    assert "heartbeat failed" in result["jobs_lease_lost"][0]["error"]


@pytest.mark.parametrize("interval", [0, 2, True])
def test_worker_rejects_invalid_heartbeat_interval(tmp_path, interval):
    queue = queue_with_jobs(tmp_path, count=0)
    with pytest.raises(ValueError, match="heartbeat_interval_seconds"):
        run_research_job_batch(
            queue, "worker-a", lambda payload: SAFE_RESULT, now_utc=NOW,
            lease_seconds=2, heartbeat_interval_seconds=interval,
        )


def test_checkpoint_executor_resumes_from_verified_frozen_checkpoint(tmp_path):
    queue = ResearchJobQueue(tmp_path / "checkpoint-worker.sqlite3")
    payload = {
        "cycle": "cycle-1",
        "manifest_fingerprint": "sha256:manifest-a",
        "dataset_fingerprint": "sha256:dataset-a",
    }
    queue.enqueue("job-1", "cycle-1", payload, scheduled_at_utc=NOW, now_utc=NOW)
    seen = []

    def execute(job_payload, latest, save_checkpoint):
        seen.append(None if latest is None else latest["checkpoint_key"])
        if latest is None:
            save_checkpoint("fold-1", {
                "manifest_fingerprint": job_payload["manifest_fingerprint"],
                "dataset_fingerprint": job_payload["dataset_fingerprint"],
                "completed_folds": 1,
            })
            raise RuntimeError("simulated interruption after durable fold")
        assert latest["payload"]["completed_folds"] == 1
        return SAFE_RESULT

    first = run_research_job_batch(
        queue, "worker-a", lambda _: SAFE_RESULT, now_utc=NOW,
        checkpoint_executor=execute, retry_delay_seconds=0,
    )
    assert first["jobs_failed_or_requeued"][0]["status"] == "queued"

    second = run_research_job_batch(
        queue, "worker-b", lambda _: SAFE_RESULT, now_utc=NOW,
        checkpoint_executor=execute,
    )
    assert second["jobs_completed"] == [{"job_id": "job-1", "status": "completed"}]
    assert seen == [None, "fold-1"]
    assert len(queue.list_checkpoints("job-1")) == 1


def test_checkpoint_executor_rejects_frozen_manifest_or_dataset_mismatch(tmp_path):
    queue = ResearchJobQueue(tmp_path / "checkpoint-mismatch.sqlite3")
    payload = {
        "manifest_fingerprint": "sha256:manifest-a",
        "dataset_fingerprint": "sha256:dataset-a",
    }
    queue.enqueue("job-1", "cycle-1", payload, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-old", now_utc=NOW)
    queue.save_checkpoint("job-1", "worker-old", "fold-1", {
        "manifest_fingerprint": "sha256:manifest-other",
        "dataset_fingerprint": "sha256:dataset-a",
        "completed_folds": 1,
    }, now_utc=NOW)
    queue.fail("job-1", "worker-old", "interrupted", now_utc=NOW, retry_delay_seconds=0)

    result = run_research_job_batch(
        queue, "worker-new", lambda _: SAFE_RESULT, now_utc=NOW,
        checkpoint_executor=lambda *args: SAFE_RESULT,
    )
    assert result["jobs_failed_or_requeued"][0]["status"] == "queued"
    assert "frozen manifest and dataset" in result["jobs_failed_or_requeued"][0]["error"]
    assert queue.get_job("job-1")["status"] == "queued"


def test_checkpoint_executor_requires_frozen_identity_fields(tmp_path):
    queue = queue_with_jobs(tmp_path, count=1)
    result = run_research_job_batch(
        queue, "worker-a", lambda _: SAFE_RESULT, now_utc=NOW,
        checkpoint_executor=lambda *args: SAFE_RESULT,
    )
    assert result["jobs_failed_or_requeued"][0]["status"] == "queued"
    assert "manifest_fingerprint" in result["jobs_failed_or_requeued"][0]["error"]
