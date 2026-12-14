from datetime import datetime, timedelta, timezone

from omegaplus_engine.strategy.research_job_queue import ResearchJobQueue
from omegaplus_engine.strategy.research_job_worker import run_research_job_batch


NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)
SAFE_RESULT = {
    "research_only": True,
    "candidate_modified": False,
    "experiment_created": False,
    "promotion_eligible": False,
    "deployment_authorized": False,
    "production_model_changed": False,
}


def test_worker_reports_lease_loss_and_expired_job_can_be_reclaimed(tmp_path):
    queue = ResearchJobQueue(tmp_path / "jobs.sqlite")
    queue.enqueue(
        "lease-boundary-job",
        "lease-boundary-idempotency",
        {"job_type": "test"},
        scheduled_at_utc=NOW,
        now_utc=NOW,
    )
    after_expiry = NOW + timedelta(seconds=2)
    clock_values = iter((NOW, after_expiry))

    result = run_research_job_batch(
        queue,
        "slow-worker",
        lambda _payload: SAFE_RESULT,
        now_utc=NOW,
        max_jobs=1,
        lease_seconds=1,
        clock=lambda: next(clock_values),
    )

    assert result["jobs_claimed"] == 1
    assert result["jobs_completed"] == []
    assert result["jobs_failed_or_requeued"] == []
    assert result["jobs_lease_lost"] == [
        {"job_id": "lease-boundary-job", "error": "job lease has expired"}
    ]
    assert queue.get_job("lease-boundary-job")["status"] == "running"

    recovered = queue.claim_next("recovery-worker", now_utc=after_expiry, lease_seconds=30)
    assert recovered is not None
    assert recovered["job_id"] == "lease-boundary-job"
    assert recovered["status"] == "running"
    assert recovered["lease_owner"] == "recovery-worker"

    event_types = [event["event_type"] for event in queue.list_events("lease-boundary-job")]
    assert "lease_expired" in event_types
    assert event_types[-1] == "claimed"
