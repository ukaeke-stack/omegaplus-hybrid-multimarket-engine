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


def test_trusted_service_revocation_prevents_worker_executor_invocation(tmp_path):
    from omegaplus_engine.strategy.research_approval_service import (
        AuthenticatedResearchPrincipal,
        ResearchApprovalService,
    )

    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    queue = ResearchJobQueue(tmp_path / "jobs.sqlite")
    hypothesis_id = registry.enqueue(proposal(), created_at_utc=NOW)
    principal = AuthenticatedResearchPrincipal(
        "reviewer:trusted",
        frozenset({"research_approval:review", "research_approval:revoke"}),
    )
    service = ResearchApprovalService(registry, lambda credential: principal if credential == "valid-session" else None)
    service.approve_or_reject(
        "valid-session", hypothesis_id, "approved_for_validation",
        note="Reviewed before queueing.", occurred_at_utc=NOW,
    )
    job = enqueue_approved_hypothesis_job(
        queue, registry, hypothesis_id, scheduled_at_utc=NOW, now_utc=NOW,
    )
    service.revoke(
        "valid-session", hypothesis_id,
        note="Approval withdrawn before worker execution.",
        occurred_at_utc=NOW.replace(second=1),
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
        queue, "trusted-approval-worker", guarded,
        now_utc=NOW.replace(second=2), max_jobs=1,
    )

    assert result["jobs_completed"] == []
    assert len(result["jobs_failed_or_requeued"]) == 1
    assert queue.get_job(job["job_id"])["status"] == "failed"
    assert executed == []
    registry.close()


def test_trusted_service_approval_is_consumed_by_worker_and_replay_is_idempotent(tmp_path):
    from omegaplus_engine.strategy.research_approval_service import (
        AuthenticatedResearchPrincipal,
        ResearchApprovalService,
    )

    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    queue = ResearchJobQueue(tmp_path / "jobs.sqlite")
    hypothesis_id = registry.enqueue(proposal(), created_at_utc=NOW)
    principal = AuthenticatedResearchPrincipal(
        "reviewer:trusted", frozenset({"research_approval:review"}),
    )
    service = ResearchApprovalService(
        registry, lambda credential: principal if credential == "valid-session" else None,
    )
    approval_id = service.approve_or_reject(
        "valid-session", hypothesis_id, "approved_for_validation",
        note="Approved for bounded research validation.", occurred_at_utc=NOW,
    )
    job = enqueue_approved_hypothesis_job(
        queue, registry, hypothesis_id, scheduled_at_utc=NOW, now_utc=NOW,
    )
    calls = []
    guarded = bind_approved_hypothesis_executor(
        registry,
        lambda payload: calls.append(payload["hypothesis_id"]) or {
            "hypothesis_id": payload["hypothesis_id"],
            "research_only": True, "candidate_modified": False,
            "experiment_created": False, "promotion_eligible": False,
            "deployment_authorized": False, "production_model_changed": False,
        },
    )
    first = run_research_job_batch(
        queue, "trusted-approval-worker", guarded, now_utc=NOW, max_jobs=1,
    )
    second = guarded(job["payload"])

    assert first["jobs_completed"] == [{"job_id": job["job_id"], "status": "completed"}]
    assert len(calls) == 1
    assert second["hypothesis_id"] == hypothesis_id
    assert registry.get_accepted_result(hypothesis_id, approval_id)["result"] == second
    registry.close()


def test_worker_rejects_approval_at_exact_expiry_boundary_before_executor(tmp_path):
    from datetime import timedelta
    from omegaplus_engine.strategy.research_approval_service import (
        AuthenticatedResearchPrincipal,
        ResearchApprovalService,
    )

    base = datetime.now(timezone.utc).replace(microsecond=0)
    expiry = base + timedelta(minutes=5)
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    queue = ResearchJobQueue(tmp_path / "jobs.sqlite")
    hypothesis_id = registry.enqueue(proposal(), created_at_utc=base)
    principal = AuthenticatedResearchPrincipal(
        "reviewer:expiry",
        frozenset({"research_approval:review"}),
    )
    service = ResearchApprovalService(
        registry, lambda credential: principal if credential == "valid-session" else None,
    )
    service.approve_or_reject(
        "valid-session", hypothesis_id, "approved_for_validation",
        note="Short-lived approval for expiry-boundary test.",
        occurred_at_utc=base, expires_at_utc=expiry,
    )
    job = enqueue_approved_hypothesis_job(
        queue, registry, hypothesis_id,
        scheduled_at_utc=base, now_utc=base,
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
        clock=lambda: expiry,
    )

    result = run_research_job_batch(
        queue, "expiry-boundary-worker", guarded,
        now_utc=expiry, max_jobs=1,
    )

    assert result["jobs_completed"] == []
    assert len(result["jobs_failed_or_requeued"]) == 1
    assert queue.get_job(job["job_id"])["status"] == "failed"
    assert executed == []
    assert "expired" in queue.get_job(job["job_id"])["last_error"]
    registry.close()


def test_worker_lease_reclaim_replays_durable_acceptance_without_reexecution(tmp_path):
    from datetime import timedelta

    registry, queue, job = approved_job(tmp_path)
    calls = []
    guarded = bind_approved_hypothesis_executor(
        registry,
        lambda payload: calls.append(payload["hypothesis_id"]) or {
            "hypothesis_id": payload["hypothesis_id"],
            "research_only": True,
            "candidate_modified": False,
            "experiment_created": False,
            "promotion_eligible": False,
            "deployment_authorized": False,
            "production_model_changed": False,
        },
    )
    later = NOW + timedelta(seconds=2)
    clock_values = iter((NOW, later))
    first = run_research_job_batch(
        queue, "worker-one", guarded, now_utc=NOW,
        lease_seconds=1, clock=lambda: next(clock_values), max_jobs=1,
    )

    assert first["jobs_completed"] == []
    assert len(first["jobs_lease_lost"]) == 1
    assert queue.get_job(job["job_id"])["status"] == "running"
    assert len(calls) == 1
    approval_id = job["payload"]["approval"]["event_id"]
    assert registry.get_accepted_result(
        job["payload"]["hypothesis_id"], approval_id
    ) is not None

    second = run_research_job_batch(
        queue, "worker-two", guarded, now_utc=later,
        lease_seconds=1, clock=lambda: later, max_jobs=1,
    )

    assert second["jobs_claimed"] == 1
    assert second["jobs_completed"] == [
        {"job_id": job["job_id"], "status": "completed"}
    ]
    assert queue.get_job(job["job_id"])["attempts"] == 2
    assert len(calls) == 1
    registry.close()


def test_expired_approval_stays_blocked_after_worker_lease_reclamation(tmp_path):
    from datetime import timedelta
    from omegaplus_engine.strategy.research_approval_service import (
        AuthenticatedResearchPrincipal,
        ResearchApprovalService,
    )

    expiry = NOW + timedelta(minutes=5)
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    queue = ResearchJobQueue(tmp_path / "jobs.sqlite")
    hypothesis_id = registry.enqueue(proposal(), created_at_utc=NOW)
    principal = AuthenticatedResearchPrincipal(
        "reviewer:lease-expiry",
        frozenset({"research_approval:review"}),
    )
    service = ResearchApprovalService(
        registry,
        lambda credential: principal if credential == "valid-session" else None,
    )
    service.approve_or_reject(
        "valid-session", hypothesis_id, "approved_for_validation",
        note="Approval expires while the queued worker lease is abandoned.",
        occurred_at_utc=NOW, expires_at_utc=expiry,
    )
    job = enqueue_approved_hypothesis_job(
        queue, registry, hypothesis_id,
        scheduled_at_utc=NOW, now_utc=NOW,
    )

    abandoned = queue.claim_next(
        "worker-abandoned", now_utc=NOW, lease_seconds=1,
    )
    assert abandoned["job_id"] == job["job_id"]
    assert abandoned["attempts"] == 1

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
        clock=lambda: expiry,
    )
    reclaimed = run_research_job_batch(
        queue, "worker-reclaimer", guarded,
        now_utc=expiry, clock=lambda: expiry,
        lease_seconds=30, max_jobs=1,
    )

    stored = queue.get_job(job["job_id"])
    assert reclaimed["jobs_claimed"] == 1
    assert reclaimed["jobs_completed"] == []
    assert len(reclaimed["jobs_failed_or_requeued"]) == 1
    assert stored["status"] == "failed"
    assert stored["attempts"] == 2
    assert executed == []
    events = queue.list_events(job["job_id"])
    assert any(event["event_type"] == "lease_expired" for event in events)
    assert events[-1]["event_type"] == "failed"
    assert events[-1]["details"]["permanent"] is True
    assert registry.get_accepted_result(
        hypothesis_id, job["payload"]["approval"]["event_id"]
    ) is None
    registry.close()
