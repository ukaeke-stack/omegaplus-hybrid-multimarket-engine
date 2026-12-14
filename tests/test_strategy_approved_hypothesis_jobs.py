from datetime import datetime, timezone
import hashlib
import json

import pytest

from omegaplus_engine.strategy.approved_hypothesis_jobs import (
    bind_approved_hypothesis_executor,
    enqueue_approved_hypothesis_job,
)
from omegaplus_engine.strategy.hypothesis_registry import (
    ApprovalAuthorizationError,
    ResearchHypothesisRegistry,
)
from omegaplus_engine.strategy.research_job_queue import (
    PermanentResearchJobError,
    ResearchJobQueue,
)

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)


def make_proposal():
    identity = {
        "market_id": "over_2_5",
        "candidate_id": "candidate-a",
        "benchmark_id": "baseline-v1",
        "evidence_fingerprint": "sha256:" + "b" * 64,
    }
    fingerprint = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "hypothesis_id": "hypothesis_" + fingerprint[:24],
        "hypothesis_fingerprint": fingerprint,
        **identity,
        "source_screening_cycle_id": "screening_test",
        "screening_as_of_utc": "2026-12-01T00:00:00Z",
        "settled_samples": 150,
        "question": "Test reproducibility on an independent later cohort.",
        "required_next_step": "independent_hypothesis_review_and_prospective_validation",
        "status": "awaiting_research_review",
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
    }


def test_only_human_approved_hypothesis_can_be_enqueued(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    queue = ResearchJobQueue(tmp_path / "jobs.sqlite")
    proposal = make_proposal()
    hypothesis_id = registry.enqueue(proposal, created_at_utc=NOW)

    with pytest.raises(ValueError, match="explicitly approved"):
        enqueue_approved_hypothesis_job(
            queue, registry, hypothesis_id, scheduled_at_utc=NOW, now_utc=NOW
        )

    registry.record_review(
        hypothesis_id, "approved_for_validation", actor="reviewer-1",
        note="Independent holdout protocol reviewed.", occurred_at_utc=NOW,
    )
    job = enqueue_approved_hypothesis_job(
        queue, registry, hypothesis_id, scheduled_at_utc=NOW, now_utc=NOW
    )
    assert job["status"] == "queued"
    assert job["payload"]["job_type"] == "approved_hypothesis_validation"
    assert job["payload"]["approval"]["actor"] == "reviewer-1"
    assert job["payload"]["promotion_eligible"] is False
    registry.close()


def test_guarded_executor_rechecks_registry_approval_and_exact_snapshot(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    proposal = make_proposal()
    hypothesis_id = registry.enqueue(proposal, created_at_utc=NOW)
    registry.record_review(
        hypothesis_id, "approved_for_validation", actor="reviewer-1",
        note="Approved after protocol review.", occurred_at_utc=NOW,
    )
    queue = ResearchJobQueue(tmp_path / "jobs.sqlite")
    job = enqueue_approved_hypothesis_job(
        queue, registry, hypothesis_id, scheduled_at_utc=NOW, now_utc=NOW
    )
    seen = []
    expected_result = {
        "research_only": True,
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "production_model_changed": False,
        "summary": "validation prepared",
    }
    guarded = bind_approved_hypothesis_executor(
        registry, lambda payload: seen.append(payload["hypothesis_id"]) or expected_result
    )
    assert guarded(job["payload"]) == expected_result
    assert seen == [hypothesis_id]

    forged = {**job["payload"], "proposal": {**proposal, "candidate_id": "forged"}}
    with pytest.raises(ValueError, match="immutable registry"):
        guarded(forged)

    forged_approval = {**job["payload"], "approval": {**job["payload"]["approval"], "actor": "system"}}
    with pytest.raises(ValueError, match="current human approval event snapshot"):
        guarded(forged_approval)
    registry.close()


def test_guarded_executor_rejects_wrong_job_type_and_unsafe_flags(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    guarded = bind_approved_hypothesis_executor(registry, lambda payload: {"ok": True})
    with pytest.raises(ValueError, match="unsupported"):
        guarded({"schema_version": 1, "job_type": "arbitrary"})
    with pytest.raises(ValueError, match="unsafe authorization"):
        guarded({
            "schema_version": 1, "job_type": "approved_hypothesis_validation",
            "research_only": True, "candidate_modified": False, "experiment_created": False,
            "promotion_eligible": True, "deployment_authorized": False,
            "production_model_changed": False,
        })
    registry.close()

def test_expired_approval_cannot_be_enqueued(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    queue = ResearchJobQueue(tmp_path / "jobs.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    expiry = NOW.replace(minute=5)
    registry.record_review(
        hypothesis_id, "approved_for_validation", actor="reviewer-1",
        note="Time-limited approval.", occurred_at_utc=NOW,
        expires_at_utc=expiry,
    )

    with pytest.raises(ApprovalAuthorizationError, match="expired"):
        enqueue_approved_hypothesis_job(
            queue, registry, hypothesis_id,
            scheduled_at_utc=expiry, now_utc=expiry,
        )
    assert queue.claim_next("expiry-check", now_utc=expiry) is None
    registry.close()


def test_guarded_executor_blocks_expired_approval_before_computation(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    proposal = make_proposal()
    hypothesis_id = registry.enqueue(proposal, created_at_utc=NOW)
    expiry = NOW.replace(minute=5)
    registry.record_review(
        hypothesis_id, "approved_for_validation", actor="reviewer-1",
        note="Time-limited approval.", occurred_at_utc=NOW,
        expires_at_utc=expiry,
    )
    queue = ResearchJobQueue(tmp_path / "jobs.sqlite")
    job = enqueue_approved_hypothesis_job(
        queue, registry, hypothesis_id, scheduled_at_utc=NOW, now_utc=NOW
    )
    called = []
    guarded = bind_approved_hypothesis_executor(
        registry, lambda payload: called.append(payload) or {}
    )

    with pytest.raises(PermanentResearchJobError, match="expired"):
        guarded(job["payload"])
    assert called == []
    registry.close()
