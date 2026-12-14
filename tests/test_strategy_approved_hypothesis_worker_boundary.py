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
    executions = registry.reconcile_executions()
    assert len(executions) == 1
    assert executions[0]["lifecycle_status"] == "completed"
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
    executions = registry.reconcile_executions()
    assert len(executions) == 1
    assert executions[0]["lifecycle_status"] == "failed"
    events = registry.list_execution_events(executions[0]["execution_id"])
    assert [event["event_type"] for event in events] == ["started", "failed"]
    assert "controlled research executor failure" in events[-1]["note"]
    registry.close()


def test_interrupted_execution_remains_unresolved_not_completed(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    hypothesis_id = job["payload"]["hypothesis_id"]
    approval_id = job["payload"]["approval"]["event_id"]

    execution_id = registry.authorize_execution(hypothesis_id, approval_id)

    reconciled = registry.reconcile_executions()
    assert reconciled == [{
        "execution_id": execution_id,
        "hypothesis_id": hypothesis_id,
        "approval_event_id": approval_id,
        "started_at_utc": reconciled[0]["started_at_utc"],
        "latest_event_type": "started",
        "lifecycle_status": "unresolved",
    }]
    registry.close()



def test_execution_lifecycle_database_rejects_invalid_event_sequences(tmp_path):
    import sqlite3
    import pytest

    registry, queue, job = approved_job(tmp_path)
    hypothesis_id = job["payload"]["hypothesis_id"]
    approval_id = job["payload"]["approval"]["event_id"]
    execution_id = registry.authorize_execution(hypothesis_id, approval_id)

    # A second start cannot be appended, even by bypassing the registry API.
    with pytest.raises(sqlite3.IntegrityError, match="invalid execution lifecycle transition"):
        registry._connection.execute(
            "INSERT INTO research_hypothesis_execution_events "
            "(event_id, execution_id, event_type, occurred_at_utc, note) "
            "VALUES (?, ?, 'started', ?, '')",
            ("duplicate-start", execution_id, NOW.isoformat()),
        )

    registry.finish_execution(execution_id, "completed")

    # Terminal states are final; direct SQL cannot append another terminal event.
    with pytest.raises(sqlite3.IntegrityError, match="invalid execution lifecycle transition"):
        registry._connection.execute(
            "INSERT INTO research_hypothesis_execution_events "
            "(event_id, execution_id, event_type, occurred_at_utc, note) "
            "VALUES (?, ?, 'failed', ?, '')",
            ("second-terminal", execution_id, NOW.isoformat()),
        )

    events = registry.list_execution_events(execution_id)
    assert [event["event_type"] for event in events] == ["started", "completed"]
    registry.close()
