"""Bind queued research execution to an immutable, explicit human approval."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Mapping

from omegaplus_engine.strategy.hypothesis_registry import (
    ApprovalAuthorizationError,
    ResearchHypothesisRegistry,
)
from omegaplus_engine.strategy.research_job_queue import ResearchJobQueue
from omegaplus_engine.strategy.research_job_worker import PermanentResearchJobError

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
    try:
        registry.assert_current_approval(
            hypothesis_id, approval["event_id"], now_utc=now_utc
        )
    except ApprovalAuthorizationError as exc:
        raise ValueError(str(exc)) from exc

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
    *,
    clock: Callable[[], datetime] | None = None,
) -> ResearchExecutor:
    """Wrap a domain executor with a fresh registry approval check per job.

    Inject clock for deterministic expiry checks; production defaults to UTC now.
    """
    if not isinstance(registry, ResearchHypothesisRegistry):
        raise ValueError("registry must be a ResearchHypothesisRegistry")
    if not callable(executor):
        raise ValueError("executor must be callable")
    if clock is not None and not callable(clock):
        raise ValueError("clock must be callable")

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
            raise ValueError("queued approval does not match the current human approval event record")

        # Replay a durable result even if approval has since expired or been revoked.
        accepted = registry.get_accepted_result(hypothesis_id, approval_event["event_id"])
        if accepted is not None:
            return accepted["result"]

        try:
            registry.assert_current_approval(
                hypothesis_id, approval_event["event_id"],
                now_utc=(clock or (lambda: datetime.now(timezone.utc)))(),
            )
        except ApprovalAuthorizationError as exc:
            raise PermanentResearchJobError(str(exc)) from exc

        result = executor(payload)
        if not isinstance(result, Mapping):
            raise ValueError("approved research executor must return a mapping")
        try:
            accepted = registry.accept_result(
                hypothesis_id, approval["event_id"], dict(result)
            )
        except ApprovalAuthorizationError as exc:
            raise PermanentResearchJobError(
                "approval expired, was revoked, or became invalid before atomic result acceptance; result discarded"
            ) from exc
        return accepted["result"]

    return guarded
