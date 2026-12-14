"""Bounded worker for explicitly queued evidence-gated research jobs.

The caller supplies the domain executor so dataset loading and frozen research
inputs remain explicit. Every completed result must prove it stayed research-only.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable, Mapping, Any

from omegaplus_engine.strategy.research_job_queue import ResearchJobQueue

class PermanentResearchJobError(ValueError):
    """Authorization is permanently invalid; retrying this job is unsafe."""


ResearchExecutor = Callable[[Mapping[str, Any]], Mapping[str, Any]]
UtcClock = Callable[[], datetime]


def run_research_job_batch(
    queue: ResearchJobQueue, worker_id: str, executor: ResearchExecutor, *,
    now_utc: datetime, max_jobs: int = 1, lease_seconds: int = 3600,
    retry_delay_seconds: int = 60, clock: UtcClock | None = None,
    expired_lease_guard: Callable[[Mapping[str, Any]], bool] | None = None,
) -> dict:
    """Claim and execute at most max_jobs due jobs in this invocation.

    Supply clock in production so lease checks use the actual time after
    executor work. now_utc remains the deterministic fallback for tests and
    callers whose executor is guaranteed to finish within the lease.
    """
    if not isinstance(queue, ResearchJobQueue):
        raise ValueError("queue must be a ResearchJobQueue")
    if not isinstance(worker_id, str) or not worker_id.strip():
        raise ValueError("worker_id must be non-empty")
    if not callable(executor):
        raise ValueError("executor must be callable")
    if clock is not None and not callable(clock):
        raise ValueError("clock must be callable")
    if expired_lease_guard is not None and not callable(expired_lease_guard):
        raise ValueError("expired_lease_guard must be callable")
    if isinstance(max_jobs, bool) or not isinstance(max_jobs, int) or not 1 <= max_jobs <= 10:
        raise ValueError("max_jobs must be an integer from 1 to 10")

    current_time = clock or (lambda: now_utc)
    effective_expired_lease_guard = expired_lease_guard
    if effective_expired_lease_guard is None:
        effective_expired_lease_guard = getattr(executor, "_expired_lease_guard", None)
    if effective_expired_lease_guard is not None and not callable(effective_expired_lease_guard):
        raise ValueError("executor expired-lease guard must be callable")
    completed, failed, lease_lost = [], [], []
    for _ in range(max_jobs):
        claimed_at = current_time()
        job = queue.claim_next(
            worker_id, now_utc=claimed_at, lease_seconds=lease_seconds,
            expired_lease_guard=effective_expired_lease_guard,
        )
        if job is None:
            break
        finished_at = None
        try:
            execution_payload = dict(job["payload"])
            execution_payload["_research_job_context"] = {"job_id": job["job_id"]}
            result = executor(execution_payload)
            if not isinstance(result, Mapping):
                raise ValueError("research executor must return a mapping")
            if (result.get("research_only") is not True
                    or result.get("candidate_modified") is not False
                    or result.get("experiment_created") is not False
                    or result.get("promotion_eligible") is not False
                    or result.get("deployment_authorized") is not False
                    or result.get("production_model_changed") is not False):
                raise ValueError("research executor result violated the research-only boundary")
            finished_at = current_time()
            stored = queue.complete(job["job_id"], worker_id, now_utc=finished_at, result=dict(result))
            completed.append({"job_id": job["job_id"], "status": stored["status"]})
        except Exception as exc:
            if finished_at is None:
                finished_at = current_time()
            try:
                if isinstance(exc, PermanentResearchJobError):
                    stored = queue.fail_permanently(
                        job["job_id"], worker_id, str(exc) or exc.__class__.__name__, now_utc=finished_at,
                    )
                else:
                    stored = queue.fail(
                        job["job_id"], worker_id, str(exc) or exc.__class__.__name__,
                        now_utc=finished_at, retry_delay_seconds=retry_delay_seconds,
                    )
            except RuntimeError as lease_error:
                lease_lost.append({"job_id": job["job_id"], "error": str(lease_error)})
                continue
            failed.append({"job_id": job["job_id"], "status": stored["status"],
                           "error": stored["last_error"]})

    return {
        "jobs_claimed": len(completed) + len(failed) + len(lease_lost),
        "jobs_completed": completed, "jobs_failed_or_requeued": failed,
        "jobs_lease_lost": lease_lost,
        "max_jobs": max_jobs, "scheduler_started": False,
        "data_ingestion_started": False, "promotion_authorized": False,
        "deployment_authorized": False, "production_model_changed": False,
    }
