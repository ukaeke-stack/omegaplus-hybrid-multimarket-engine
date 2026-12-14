"""Bind queued research execution to an immutable, explicit human approval."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Mapping

from omegaplus_engine.strategy.hypothesis_registry import ResearchHypothesisRegistry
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
        if current["current_status"] == "approval_revoked":
            raise PermanentResearchJobError("hypothesis approval has been revoked")
        if current["current_status"] != "approved_for_validation":
            raise ValueError("hypothesis is not currently approved for validation")
        current_proposal = current["proposal"]
        if dict(proposal) != current_proposal:
            raise ValueError("queued proposal does not match the immutable registry record")
        if payload.get("hypothesis_fingerprint") != current_proposal["hypothesis_fingerprint"]:
            raise ValueError("queued hypothesis fingerprint does not match the registry record")

        events = current["events"]
        latest = events[-1] if events else None
        expected_approval = {
            "event_id": latest["event_id"],
            "actor": latest["actor"],
            "note": latest["note"],
            "occurred_at_utc": latest["occurred_at_utc"],
        } if latest else None
        if (latest is None or latest["status"] != "approved_for_validation"
                or latest["actor"].strip().casefold() == "system"
                or dict(approval) != expected_approval):
            raise ValueError("queued approval does not match the current human approval event")

        try:
            execution_id = registry.authorize_execution(hypothesis_id, latest["event_id"])
            job_context = payload.get("_research_job_context")
            if job_context is not None:
                if (not isinstance(job_context, Mapping)
                        or not isinstance(job_context.get("job_id"), str)
                        or not job_context["job_id"].strip()):
                    raise ValueError("worker queue job context is invalid")
                registry.link_execution_job(execution_id, job_context["job_id"])
        except ValueError as exc:
            if "approval has been revoked" in str(exc):
                raise PermanentResearchJobError(str(exc)) from exc
            raise

        try:
            result = executor(payload)
            if not isinstance(result, Mapping):
                raise ValueError("approved hypothesis executor must return a mapping")
            if result.get("hypothesis_id") != hypothesis_id:
                raise ValueError("executor result does not match the approved hypothesis identity")
        except Exception as exc:
            registry.finish_execution(
                execution_id, "failed", note=f"{type(exc).__name__}: {exc}"[:2000]
            )
            raise
        registry.finish_execution(execution_id, "completed")
        return result

    # Let the generic worker inherit the registry's fail-closed recovery guard.
    # This prevents callers from accidentally omitting it at claim time.
    guarded._expired_lease_guard = registry.allow_expired_job_retry
    return guarded
