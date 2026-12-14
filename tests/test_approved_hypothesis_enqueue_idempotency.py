from datetime import datetime, timezone
import hashlib
import json

from omegaplus_engine.strategy.approved_hypothesis_jobs import (
    enqueue_approved_hypothesis_job,
)
from omegaplus_engine.strategy.hypothesis_registry import ResearchHypothesisRegistry
from omegaplus_engine.strategy.research_job_queue import ResearchJobQueue


NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)


def test_repeated_approved_hypothesis_enqueue_is_idempotent(tmp_path):
    identity = {
        "market_id": "over_2_5",
        "candidate_id": "candidate-idempotency-test",
        "benchmark_id": "baseline-v1",
        "evidence_fingerprint": "sha256:" + "a" * 64,
    }
    fingerprint = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    proposal = {
        "hypothesis_id": "hypothesis_" + fingerprint[:24],
        "hypothesis_fingerprint": fingerprint,
        **identity,
        "source_screening_cycle_id": "screening_idempotency_test",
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

    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    queue = ResearchJobQueue(tmp_path / "jobs.sqlite")
    hypothesis_id = registry.enqueue(proposal, created_at_utc=NOW)
    registry.record_review(
        hypothesis_id,
        "approved_for_validation",
        actor="independent-reviewer",
        note="Frozen evidence identity and protocol checked.",
        occurred_at_utc=NOW,
    )

    first = enqueue_approved_hypothesis_job(
        queue, registry, hypothesis_id, scheduled_at_utc=NOW, now_utc=NOW
    )
    repeated = enqueue_approved_hypothesis_job(
        queue, registry, hypothesis_id, scheduled_at_utc=NOW, now_utc=NOW
    )

    assert repeated["job_id"] == first["job_id"]
    assert repeated["idempotency_key"] == first["idempotency_key"]
    assert repeated["payload"] == first["payload"]
    assert repeated["status"] == "queued"
    assert [event["event_type"] for event in queue.list_events(first["job_id"])] == [
        "enqueued"
    ]
    registry.close()
