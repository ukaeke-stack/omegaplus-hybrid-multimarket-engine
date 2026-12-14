"""Bind queued research execution to an immutable, explicit human approval."""
from __future__ import annotations

from datetime import datetime
import json
from typing import Any, Callable, Mapping

from omegaplus_engine.strategy.hypothesis_registry import (
    ApprovalAuthorizationError,
    ResearchHypothesisRegistry,
)
from omegaplus_engine.strategy.research_job_queue import ResearchJobQueue
from omegaplus_engine.strategy.research_job_worker import (
    PermanentResearchJobError,
    run_research_job_batch,
)

JOB_TYPE = "approved_hypothesis_validation"
SCHEMA_VERSION = 1


def enqueue_approved_hypothesis_job(
    queue: ResearchJobQueue,
    registry: ResearchHypothesisRegistry,
    hypothesis_id: str,
    *,
    scheduled_at_utc: datetime,
    now_utc: datetime,
    max_attempts: int = 3,
) -> dict:
    """Queue one hypothesis only after a recorded human approval decision."""
    if not isinstance(queue, ResearchJobQueue):
        raise ValueError("queue must be a ResearchJobQueue")
    if not isinstance(registry, ResearchHypothesisRegistry):
        raise ValueError("registry must be a ResearchHypothesisRegistry")
    record = registry.get(hypothesis_id)
    if record["current_status"] != "approved_for_validation":
        raise ValueError("hypothesis must be explicitly approved for validation")
    events = record["events"]
    approval = events[-1] if events else None
    if (not approval or approval["status"] != "approved_for_validation"
            or not approval["actor"].strip()
            or approval["actor"].strip().casefold() == "system"):
        raise ValueError("a named human approval event is required")

    registry.assert_current_approval(
        hypothesis_id, approval["event_id"], now_utc=now_utc
    )

    proposal = record["proposal"]
    payload = {
        "schema_version": SCHEMA_VERSION,
        "job_type": JOB_TYPE,
        "hypothesis_id": hypothesis_id,
        "hypothesis_fingerprint": proposal["hypothesis_fingerprint"],
        "proposal": proposal,
        "approval": {
            "event_id": approval["event_id"],
            "actor": approval["actor"],
            "note": approval["note"],
            "occurred_at_utc": approval["occurred_at_utc"],
        },
        "research_only": True,
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "production_model_changed": False,
    }
    return queue.enqueue(
        "validation:" + hypothesis_id,
        "approved-hypothesis:" + hypothesis_id + ":" + approval["event_id"],
        payload,
        scheduled_at_utc=scheduled_at_utc,
        now_utc=now_utc,
        max_attempts=max_attempts,
    )


ResearchExecutor = Callable[[Mapping[str, Any]], Mapping[str, Any]]


def bind_approved_hypothesis_executor(
    registry: ResearchHypothesisRegistry,
    executor: ResearchExecutor,
) -> ResearchExecutor:
    """Wrap a domain executor with a fresh registry approval check per job."""
    if not isinstance(registry, ResearchHypothesisRegistry):
        raise ValueError("registry must be a ResearchHypothesisRegistry")
    if not callable(executor):
        raise ValueError("executor must be callable")

    def guarded(payload: Mapping[str, Any]) -> Mapping[str, Any]:
        if not isinstance(payload, Mapping):
            raise ValueError("approved research job payload must be a mapping")
        if payload.get("schema_version") != SCHEMA_VERSION or payload.get("job_type") != JOB_TYPE:
            raise ValueError("unsupported approved research job contract")
        if (payload.get("research_only") is not True
                or payload.get("candidate_modified") is not False
                or payload.get("experiment_created") is not False
                or payload.get("promotion_eligible") is not False
                or payload.get("deployment_authorized") is not False
                or payload.get("production_model_changed") is not False):
            raise ValueError("approved research job contains an unsafe authorization flag")

        hypothesis_id = payload.get("hypothesis_id")
        approval = payload.get("approval")
        proposal = payload.get("proposal")
        if (not isinstance(hypothesis_id, str) or not hypothesis_id.strip()
                or not isinstance(approval, Mapping) or not isinstance(proposal, Mapping)):
            raise ValueError("approved research job lacks its approval or proposal snapshot")

        current = registry.get(hypothesis_id)
        current_proposal = current["proposal"]
        if dict(proposal) != current_proposal:
            raise ValueError("queued proposal does not match the immutable registry record")
        if payload.get("hypothesis_fingerprint") != current_proposal["hypothesis_fingerprint"]:
            raise ValueError("queued hypothesis fingerprint does not match the registry record")

        events = current["events"]
        approval_event = next(
            (event for event in events if event["event_id"] == approval.get("event_id")),
            None,
        )
        expected_approval = {
            "event_id": approval_event["event_id"],
            "actor": approval_event["actor"],
            "note": approval_event["note"],
            "occurred_at_utc": approval_event["occurred_at_utc"],
        } if approval_event else None
        if (approval_event is None
                or approval_event["status"] != "approved_for_validation"
                or approval_event["actor"].strip().casefold() == "system"
                or dict(approval) != expected_approval):
            raise ValueError("queued approval does not match the current human approval event snapshot")

        # A worker may crash after the registry's durable acceptance commit but
        # before the separate queue-completion transaction. Recover that exact
        # accepted result before checking current approval status or recomputing.
        accepted = registry.get_accepted_result(hypothesis_id, approval_event["event_id"])
        if accepted is not None:
            return accepted["result"]

        latest = events[-1] if events else None
        if (current["current_status"] != "approved_for_validation"
                or latest is None
                or latest["event_id"] != approval_event["event_id"]):
            raise PermanentResearchJobError(
                "hypothesis is no longer approved; this queued job is permanently invalid"
            )

        # Recheck expiry at execution time, not only when the job was queued.
        # The check uses the registry's current clock and occurs before expensive
        # research computation begins.
        try:
            registry.assert_current_approval(
                hypothesis_id, approval_event["event_id"]
            )
        except ApprovalAuthorizationError as exc:
            raise PermanentResearchJobError(
                "approval is expired or no longer current; research execution blocked"
            ) from exc

        # Run research computation outside SQLite transactions. The executor
        # must be side-effect-free; accept_result performs the final atomic
        # authorization and expiry check before the result becomes canonical.
        result = executor(payload)
        if not isinstance(result, Mapping):
            raise ValueError("approved research executor must return a mapping")
        try:
            accepted = registry.accept_result(
                hypothesis_id, approval["event_id"], dict(result)
            )
        except ApprovalAuthorizationError as exc:
            raise PermanentResearchJobError(
                "approval was revoked before result acceptance; computed result discarded"
            ) from exc
        return accepted["result"]

    return guarded


def bind_approved_hypothesis_expired_lease_guard(
    registry: ResearchHypothesisRegistry,
) -> Callable[[Mapping[str, Any]], bool]:
    """Allow expired-lease reclamation only when durable acceptance already exists.

    An expired lease does not prove the previous worker stopped. For approved
    hypothesis jobs, a persisted accepted result is the only automatic recovery
    proof: the guarded executor can replay that exact result without recomputing.
    Missing, malformed, or not-yet-accepted work remains blocked for manual review.
    """
    if not isinstance(registry, ResearchHypothesisRegistry):
        raise ValueError("registry must be a ResearchHypothesisRegistry")

    def may_reclaim(job: Mapping[str, Any]) -> bool:
        if not isinstance(job, Mapping):
            return False
        encoded = job.get("payload_json")
        if not isinstance(encoded, str) or not encoded:
            return False
        try:
            payload = json.loads(encoded)
        except (TypeError, ValueError):
            return False
        if not isinstance(payload, dict):
            return False
        # This guard is scoped to approved-hypothesis work. Other job types
        # retain the queue's normal lease-recovery behavior.
        if payload.get("job_type") != JOB_TYPE:
            return True
        if payload.get("schema_version") != SCHEMA_VERSION:
            return False
        hypothesis_id = payload.get("hypothesis_id")
        approval = payload.get("approval")
        if (not isinstance(hypothesis_id, str) or not hypothesis_id.strip()
                or not isinstance(approval, dict)):
            return False
        approval_event_id = approval.get("event_id")
        if not isinstance(approval_event_id, str) or not approval_event_id.strip():
            return False
        try:
            accepted = registry.get_accepted_result(hypothesis_id, approval_event_id)
        except (KeyError, ValueError):
            return False
        return accepted is not None

    return may_reclaim



def run_approved_hypothesis_job_batch(
    queue: ResearchJobQueue,
    registry: ResearchHypothesisRegistry,
    worker_id: str,
    executor: ResearchExecutor,
    *,
    now_utc: datetime,
    max_jobs: int = 1,
    lease_seconds: int = 3600,
    retry_delay_seconds: int = 60,
    clock: Callable[[], datetime] | None = None,
) -> dict:
    """Run approved-hypothesis jobs with both authorization and recovery guards wired.

    Callers should use this boundary rather than the generic worker directly:
    it binds current human approval checks and the registry-backed expired-lease
    guard together, preventing accidental omission of the recovery policy.
    """
    guarded_executor = bind_approved_hypothesis_executor(registry, executor)
    lease_guard = bind_approved_hypothesis_expired_lease_guard(registry)
    return run_research_job_batch(
        queue,
        worker_id,
        guarded_executor,
        now_utc=now_utc,
        max_jobs=max_jobs,
        lease_seconds=lease_seconds,
        retry_delay_seconds=retry_delay_seconds,
        clock=clock,
        expired_lease_guard=lease_guard,
    )
