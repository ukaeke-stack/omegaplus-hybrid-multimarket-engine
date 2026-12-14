from datetime import datetime, timezone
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

    failure = result["jobs_failed_or_requeued"][0]
    assert failure["status"] == "running"
    assert failure["failure_recorded"] is False
    assert failure["error"] == "research executor timed out"
    assert failure["failure_recording_error"] == "job lease has expired"
    assert queue.get_job("job-0")["status"] == "running"
    assert result["jobs_claimed"] == 1
