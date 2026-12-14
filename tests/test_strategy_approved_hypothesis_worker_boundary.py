import pytest
from datetime import datetime, timezone
import hashlib
import json

from omegaplus_engine.strategy.approved_hypothesis_jobs import (
    bind_approved_hypothesis_executor,
    enqueue_approved_hypothesis_job,
)
from omegaplus_engine.strategy.hypothesis_registry import ResearchHypothesisRegistry
from omegaplus_engine.strategy.research_job_queue import ResearchJobQueue
from omegaplus_engine.strategy.research_job_worker import run_research_job_batch

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)


def proposal():
    identity = {
        "market_id": "over_2_5",
        "candidate_id": "candidate-worker-test",
        "benchmark_id": "baseline-v1",
        "evidence_fingerprint": "sha256:" + "f" * 64,
    }
    fingerprint = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "hypothesis_id": "hypothesis_" + fingerprint[:24],
        "hypothesis_fingerprint": fingerprint,
        **identity,
        "source_screening_cycle_id": "screening_worker_test",
        "screening_as_of_utc": "2026-12-01T00:00:00Z",
        "settled_samples": 150,
        "question": "Validate the frozen hypothesis on a later independent cohort.",
        "required_next_step": "independent_hypothesis_review_and_prospective_validation",
        "status": "awaiting_research_review",
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
    }


def approved_job(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    queue = ResearchJobQueue(tmp_path / "jobs.sqlite")
    hypothesis_id = registry.enqueue(proposal(), created_at_utc=NOW)
    registry.record_review(
        hypothesis_id,
        "approved_for_validation",
        actor="independent-reviewer",
        note="Protocol and frozen evidence identity checked.",
        occurred_at_utc=NOW,
    )
    job = enqueue_approved_hypothesis_job(
        queue, registry, hypothesis_id, scheduled_at_utc=NOW, now_utc=NOW
    )
    return registry, queue, job


def test_worker_executes_only_through_current_human_approval_guard(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    executed = []
    domain_executor = lambda payload: executed.append(payload["hypothesis_id"]) or {
        "hypothesis_id": payload["hypothesis_id"],
        "research_only": True,
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "production_model_changed": False,
    }
    guarded = bind_approved_hypothesis_executor(registry, domain_executor)

    result = run_research_job_batch(
        queue, "approved-hypothesis-worker", guarded, now_utc=NOW, max_jobs=1
    )

    assert result["jobs_claimed"] == 1
    assert len(result["jobs_completed"]) == 1
    assert executed == [job["payload"]["hypothesis_id"]]
    assert queue.get_job(job["job_id"])["status"] == "completed"
    registry.close()


def test_worker_fails_closed_on_forged_approval_snapshot(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    original = job["payload"]
    forged = {**original, "approval": {**original["approval"], "actor": "system"}}
    queue.enqueue(
        "forged-validation-job",
        "forged-approval-snapshot",
        forged,
        scheduled_at_utc=NOW,
        now_utc=NOW,
    )
    executed = []
    guarded = bind_approved_hypothesis_executor(
        registry,
        lambda payload: executed.append(payload["hypothesis_id"]) or {
            "hypothesis_id": payload["hypothesis_id"],
            "research_only": True,
            "candidate_modified": False,
            "experiment_created": False,
            "promotion_eligible": False,
            "deployment_authorized": False,
            "production_model_changed": False,
        },
    )

    result = run_research_job_batch(
        queue, "approved-hypothesis-worker", guarded, now_utc=NOW, max_jobs=2
    )

    assert result["jobs_claimed"] == 2
    assert len(result["jobs_completed"]) == 1
    assert len(result["jobs_failed_or_requeued"]) == 1
    assert executed == [original["hypothesis_id"]]
    assert queue.get_job("forged-validation-job")["status"] == "queued"
    registry.close()

def test_worker_rejects_executor_result_claiming_candidate_mutation(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    guarded = bind_approved_hypothesis_executor(
        registry,
        lambda payload: {
            "hypothesis_id": payload["hypothesis_id"],
            "research_only": True,
            "candidate_modified": True,
            "experiment_created": False,
            "promotion_eligible": False,
            "deployment_authorized": False,
            "production_model_changed": False,
        },
    )

    result = run_research_job_batch(
        queue, "approved-hypothesis-worker", guarded, now_utc=NOW, max_jobs=1
    )

    assert result["jobs_completed"] == []
    assert len(result["jobs_failed_or_requeued"]) == 1
    assert queue.get_job(job["job_id"])["status"] == "queued"
    registry.close()

    
def test_worker_rejects_executor_result_for_a_different_hypothesis(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    guarded = bind_approved_hypothesis_executor(
        registry,
        lambda _payload: {
            "hypothesis_id": "hypothesis_unrelated",
            "research_only": True,
            "candidate_modified": False,
            "experiment_created": False,
            "promotion_eligible": False,
            "deployment_authorized": False,
            "production_model_changed": False,
        },
    )

    result = run_research_job_batch(
        queue, "approved-hypothesis-worker", guarded, now_utc=NOW, max_jobs=1
    )

    assert result["jobs_completed"] == []
    assert len(result["jobs_failed_or_requeued"]) == 1
    assert queue.get_job(job["job_id"])["status"] == "queued"
    registry.close()


def test_worker_permanently_fails_job_after_approval_revocation(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    registry.revoke_approval(
        job["payload"]["hypothesis_id"], actor="reviewer-2",
        note="Authorization withdrawn before execution.",
        occurred_at_utc=NOW.replace(hour=1),
    )
    executed = []
    guarded = bind_approved_hypothesis_executor(
        registry,
        lambda payload: executed.append(payload["hypothesis_id"]) or {
            "hypothesis_id": payload["hypothesis_id"],
            "research_only": True, "candidate_modified": False,
            "experiment_created": False, "promotion_eligible": False,
            "deployment_authorized": False, "production_model_changed": False,
        },
    )
    result = run_research_job_batch(
        queue, "approved-hypothesis-worker", guarded, now_utc=NOW.replace(hour=2), max_jobs=1
    )
    stored = queue.get_job(job["job_id"])
    assert result["jobs_claimed"] == 1
    assert result["jobs_completed"] == []
    assert len(result["jobs_failed_or_requeued"]) == 1
    assert stored["status"] == "failed"
    assert stored["attempts"] == 1
    assert executed == []
    events = queue.list_events(job["job_id"])
    assert events[-1]["event_type"] == "failed"
    assert events[-1]["details"]["permanent"] is True
    registry.close()


def test_execution_authorization_is_audited_and_revocation_blocks_later_start(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    hypothesis_id = job["payload"]["hypothesis_id"]
    approval_id = job["payload"]["approval"]["event_id"]

    execution_id = registry.authorize_execution(hypothesis_id, approval_id)
    assert execution_id.startswith("hyp_exec_")
    audit_rows = registry.list_executions(hypothesis_id)
    assert audit_rows == [{
        "execution_id": execution_id,
        "hypothesis_id": hypothesis_id,
        "approval_event_id": approval_id,
        "started_at_utc": audit_rows[0]["started_at_utc"],
    }]

    registry.revoke_approval(
        hypothesis_id,
        actor="reviewer-2",
        note="Authorization withdrawn after the first execution began.",
        occurred_at_utc=NOW.replace(hour=1),
    )
    import pytest
    with pytest.raises(ValueError, match="approval has been revoked"):
        registry.authorize_execution(hypothesis_id, approval_id)

    assert len(registry.list_executions(hypothesis_id)) == 1
    registry.close()



def test_worker_records_completed_execution_lifecycle(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    guarded = bind_approved_hypothesis_executor(
        registry,
        lambda payload: {
            "hypothesis_id": payload["hypothesis_id"],
            "research_only": True,
            "candidate_modified": False,
            "experiment_created": False,
            "promotion_eligible": False,
            "deployment_authorized": False,
            "production_model_changed": False,
        },
    )

    result = run_research_job_batch(
        queue, "approved-hypothesis-worker", guarded, now_utc=NOW, max_jobs=1
    )

    assert len(result["jobs_completed"]) == 1
    executions = registry.reconcile_executions(queue)
    assert len(executions) == 1
    assert executions[0]["job_id"] == job["job_id"]
    assert executions[0]["queue_status"] == "completed"
    assert executions[0]["lifecycle_status"] == "completed"
    assert executions[0]["reconciliation_status"] == "consistent_completed"
    events = registry.list_execution_events(executions[0]["execution_id"])
    assert [event["event_type"] for event in events] == ["started", "completed"]
    registry.close()


def test_worker_records_failed_execution_lifecycle(tmp_path):
    registry, queue, job = approved_job(tmp_path)

    def failing_executor(_payload):
        raise RuntimeError("controlled research executor failure")

    guarded = bind_approved_hypothesis_executor(registry, failing_executor)
    result = run_research_job_batch(
        queue, "approved-hypothesis-worker", guarded, now_utc=NOW, max_jobs=1
    )

    assert result["jobs_completed"] == []
    executions = registry.reconcile_executions(queue)
    assert len(executions) == 1
    assert executions[0]["job_id"] == job["job_id"]
    assert executions[0]["queue_status"] == "queued"
    assert executions[0]["lifecycle_status"] == "failed"
    assert executions[0]["reconciliation_status"] == "execution_failed_queue_retry_pending"
    events = registry.list_execution_events(executions[0]["execution_id"])
    assert [event["event_type"] for event in events] == ["started", "failed"]
    assert "controlled research executor failure" in events[-1]["note"]
    registry.close()


def test_interrupted_execution_remains_unresolved_not_completed(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    hypothesis_id = job["payload"]["hypothesis_id"]
    approval_id = job["payload"]["approval"]["event_id"]

    execution_id = registry.authorize_execution(hypothesis_id, approval_id)
    registry.link_execution_job(execution_id, job["job_id"])

    reconciled = registry.reconcile_executions(queue)
    assert reconciled == [{
        "execution_id": execution_id,
        "hypothesis_id": hypothesis_id,
        "approval_event_id": approval_id,
        "started_at_utc": reconciled[0]["started_at_utc"],
        "latest_event_type": "started",
        "lifecycle_status": "unresolved",
        "job_id": job["job_id"],
        "queue_status": "queued",
        "reconciliation_status": "execution_unresolved_queue_queued",
    }]
    registry.close()



def test_reconciliation_detects_queue_completed_but_execution_unresolved(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    hypothesis_id = job["payload"]["hypothesis_id"]
    approval_id = job["payload"]["approval"]["event_id"]
    execution_id = registry.authorize_execution(hypothesis_id, approval_id)
    registry.link_execution_job(execution_id, job["job_id"])

    claimed = queue.claim_next("recovery-test-worker", now_utc=NOW, lease_seconds=300)
    assert claimed["job_id"] == job["job_id"]
    queue.complete(job["job_id"], "recovery-test-worker", now_utc=NOW)

    reconciled = registry.reconcile_executions(queue)
    assert reconciled[0]["lifecycle_status"] == "unresolved"
    assert reconciled[0]["queue_status"] == "completed"
    assert reconciled[0]["reconciliation_status"] == "queue_completed_execution_unresolved"
    registry.close()


def test_retried_queue_job_can_have_multiple_correlated_execution_attempts(tmp_path):
    registry, queue, job = approved_job(tmp_path)

    def failing_executor(_payload):
        raise RuntimeError("first attempt fails")

    failed_guard = bind_approved_hypothesis_executor(registry, failing_executor)
    first = run_research_job_batch(
        queue, "retry-worker", failed_guard, now_utc=NOW, max_jobs=1
    )
    assert len(first["jobs_failed_or_requeued"]) == 1
    assert queue.get_job(job["job_id"])["status"] == "queued"

    successful_guard = bind_approved_hypothesis_executor(
        registry,
        lambda payload: {
            "hypothesis_id": payload["hypothesis_id"],
            "research_only": True,
            "candidate_modified": False,
            "experiment_created": False,
            "promotion_eligible": False,
            "deployment_authorized": False,
            "production_model_changed": False,
        },
    )
    second = run_research_job_batch(
        queue, "retry-worker", successful_guard,
        now_utc=NOW.replace(minute=2), max_jobs=1,
    )
    assert len(second["jobs_completed"]) == 1

    reconciled = registry.reconcile_executions(queue)
    assert len(reconciled) == 2
    assert {item["job_id"] for item in reconciled} == {job["job_id"]}
    assert [item["lifecycle_status"] for item in reconciled] == ["failed", "completed"]
    assert all(item["queue_status"] == "completed" for item in reconciled)
    assert reconciled[0]["reconciliation_status"] == "queue_completed_after_execution_failed"
    assert reconciled[1]["reconciliation_status"] == "consistent_completed"
    registry.close()



def test_reconciliation_reports_missing_queue_job_without_crashing(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    hypothesis_id = job["payload"]["hypothesis_id"]
    approval_id = job["payload"]["approval"]["event_id"]
    execution_id = registry.authorize_execution(hypothesis_id, approval_id)
    registry.link_execution_job(execution_id, "deleted-job-id")

    class MissingQueue:
        def get_job(self, _job_id):
            raise KeyError(_job_id)

    reconciled = registry.reconcile_executions(MissingQueue())
    assert reconciled[0]["queue_status"] == "missing"
    assert reconciled[0]["reconciliation_status"] == "queue_job_missing"
    registry.close()


def test_unresolved_execution_blocks_expired_lease_until_human_safe_retry_review(tmp_path):
    from datetime import timedelta

    registry, queue, job = approved_job(tmp_path)
    first_claim = queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)
    assert first_claim["job_id"] == job["job_id"]

    execution_id = registry.authorize_execution(
        job["payload"]["hypothesis_id"], job["payload"]["approval"]["event_id"]
    )
    registry.link_execution_job(execution_id, job["job_id"])

    blocked = queue.claim_next(
        "worker-b", now_utc=NOW + timedelta(seconds=11), lease_seconds=10,
        expired_lease_guard=registry.allow_expired_job_retry,
    )
    assert blocked is None
    assert queue.get_job(job["job_id"])["status"] == "running"
    assert queue.get_job(job["job_id"])["attempts"] == 1

    review_time = NOW + timedelta(days=2)
    review_id = registry.record_recovery_review(
        execution_id, "safe_to_retry", queue=queue, reviewer="independent-recovery-reviewer",
        note="Prior worker process was confirmed stopped; external side effects were ruled out.",
        reviewed_at_utc=review_time,
    )
    assert registry.list_recovery_reviews(execution_id)[0]["review_id"] == review_id
    with pytest.raises(ValueError, match="explicitly cleared for retry"):
        registry.finish_execution(execution_id, "completed")

    guarded = bind_approved_hypothesis_executor(
        registry,
        lambda payload: {
            "hypothesis_id": payload["hypothesis_id"],
            "research_only": True, "candidate_modified": False,
            "experiment_created": False, "promotion_eligible": False,
            "deployment_authorized": False, "production_model_changed": False,
        },
    )
    retried = run_research_job_batch(
        queue, "worker-b", guarded, now_utc=review_time + timedelta(seconds=1),
        max_jobs=1, expired_lease_guard=registry.allow_expired_job_retry,
    )
    assert len(retried["jobs_completed"]) == 1
    assert queue.get_job(job["job_id"])["attempts"] == 2
    assert len(registry.reconcile_executions(queue)) == 2
    registry.close()


def test_unknown_recovery_review_blocks_retry_and_duplicate_review_is_rejected(tmp_path):
    from datetime import timedelta
    import sqlite3

    registry, queue, job = approved_job(tmp_path)
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)
    execution_id = registry.authorize_execution(
        job["payload"]["hypothesis_id"], job["payload"]["approval"]["event_id"]
    )
    registry.link_execution_job(execution_id, job["job_id"])

    review_time = NOW + timedelta(days=2)
    registry.record_recovery_review(
        execution_id, "outcome_unknown", queue=queue, reviewer="independent-recovery-reviewer",
        note="The prior executor outcome cannot be established.",
        reviewed_at_utc=review_time,
    )
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint"):
        registry.record_recovery_review(
            execution_id, "safe_to_retry", queue=queue, reviewer="second-reviewer",
            note="Conflicting second decision.", reviewed_at_utc=review_time,
        )

    blocked = queue.claim_next(
        "worker-b", now_utc=review_time + timedelta(seconds=1),
        expired_lease_guard=registry.allow_expired_job_retry,
    )
    assert blocked is None
    assert queue.get_job(job["job_id"])["status"] == "running"
    assert queue.get_job(job["job_id"])["attempts"] == 1
    registry.close()

def test_bound_approved_executor_automatically_guards_expired_job_claims(tmp_path):
    from datetime import timedelta

    registry, queue, job = approved_job(tmp_path)
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)
    execution_id = registry.authorize_execution(
        job["payload"]["hypothesis_id"], job["payload"]["approval"]["event_id"]
    )
    registry.link_execution_job(execution_id, job["job_id"])

    guarded = bind_approved_hypothesis_executor(
        registry,
        lambda payload: {
            "hypothesis_id": payload["hypothesis_id"],
            "research_only": True, "candidate_modified": False,
            "experiment_created": False, "promotion_eligible": False,
            "deployment_authorized": False, "production_model_changed": False,
        },
    )
    result = run_research_job_batch(
        queue, "worker-b", guarded, now_utc=NOW + timedelta(seconds=11),
        max_jobs=1,
    )
    assert result["jobs_claimed"] == 0
    assert queue.get_job(job["job_id"])["status"] == "running"
    assert queue.get_job(job["job_id"])["attempts"] == 1
    registry.close()

def test_recovery_review_is_rejected_before_queue_lease_expiry(tmp_path):
    from datetime import timedelta

    registry, queue, job = approved_job(tmp_path)
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=60)
    execution_id = registry.authorize_execution(
        job["payload"]["hypothesis_id"], job["payload"]["approval"]["event_id"]
    )
    registry.link_execution_job(execution_id, job["job_id"])

    with pytest.raises(ValueError, match="only after the linked running job lease expires"):
        registry.record_recovery_review(
            execution_id, "safe_to_retry", queue=queue,
            reviewer="independent-reviewer", note="Premature review attempt.",
            reviewed_at_utc=NOW + timedelta(seconds=10),
        )
    assert registry.list_recovery_reviews(execution_id) == []
    registry.close()

