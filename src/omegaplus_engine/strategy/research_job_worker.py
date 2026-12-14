"""Bounded worker for explicitly queued evidence-gated research jobs.

The caller supplies the domain executor so dataset loading and frozen research
inputs remain explicit. Every completed result must prove it stayed research-only.
"""
from __future__ import annotations

from datetime import datetime, timezone
from threading import Event, Thread
from typing import Callable, Mapping, Any

from omegaplus_engine.strategy.research_job_queue import ResearchJobQueue

ResearchExecutor = Callable[[Mapping[str, Any]], Mapping[str, Any]]
CheckpointWriter = Callable[[str, Mapping[str, Any]], Mapping[str, Any]]
CheckpointExecutor = Callable[[Mapping[str, Any], Mapping[str, Any] | None, CheckpointWriter], Mapping[str, Any]]
UtcClock = Callable[[], datetime]


class LeaseHeartbeatError(RuntimeError):
    """Raised when a worker can no longer prove it owns a live lease."""



def run_research_job_batch(
    queue: ResearchJobQueue, worker_id: str, executor: ResearchExecutor, *,
    now_utc: datetime, max_jobs: int = 1, lease_seconds: int = 3600,
    retry_delay_seconds: int = 60, clock: UtcClock | None = None,
    heartbeat_interval_seconds: int | None = None,
    checkpoint_executor: CheckpointExecutor | None = None,
) -> dict:
    """Claim and execute at most max_jobs due jobs in this invocation.

    Production callers should inject a UTC clock so lease checks use the
    actual completion time. now_utc remains the deterministic fallback.
    """
    if not isinstance(queue, ResearchJobQueue):
        raise ValueError("queue must be a ResearchJobQueue")
    if not isinstance(worker_id, str) or not worker_id.strip():
        raise ValueError("worker_id must be non-empty")
    if not callable(executor):
        raise ValueError("executor must be callable")
    if checkpoint_executor is not None and not callable(checkpoint_executor):
        raise ValueError("checkpoint_executor must be callable")
    if clock is not None and not callable(clock):
        raise ValueError("clock must be callable")
    if isinstance(max_jobs, bool) or not isinstance(max_jobs, int) or not 1 <= max_jobs <= 10:
        raise ValueError("max_jobs must be an integer from 1 to 10")
    if heartbeat_interval_seconds is not None:
        if (isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int)
                or not 1 <= lease_seconds <= 3600
                or isinstance(heartbeat_interval_seconds, bool)
                or not isinstance(heartbeat_interval_seconds, int)
                or not 1 <= heartbeat_interval_seconds < lease_seconds):
            raise ValueError("heartbeat_interval_seconds must be an integer shorter than lease_seconds")

    # Heartbeat-enabled workers must use wall-clock timestamps for claim,
    # renewal, completion and retry. Reusing the invocation timestamp would
    # make completion events appear earlier than their lease-renewal events
    # and could validate completion against an obsolete point in time.
    current_time = clock or (
        (lambda: datetime.now(timezone.utc))
        if heartbeat_interval_seconds is not None else (lambda: now_utc)
    )
    completed, failed, lease_lost = [], [], []
    for _ in range(max_jobs):
        claimed_at = current_time()
        job = queue.claim_next(worker_id, now_utc=claimed_at, lease_seconds=lease_seconds)
        if job is None:
            break
        try:
            heartbeat_stop = Event()
            heartbeat_errors: list[Exception] = []
            heartbeat_thread = None
            if heartbeat_interval_seconds is not None:
                def renew_until_stopped():
                    while not heartbeat_stop.wait(heartbeat_interval_seconds):
                        try:
                            queue.renew_lease(
                                job["job_id"], worker_id,
                                now_utc=(clock() if clock is not None else datetime.now(timezone.utc)),
                                lease_seconds=lease_seconds,
                            )
                        except Exception as heartbeat_exc:
                            heartbeat_errors.append(heartbeat_exc)
                            heartbeat_stop.set()
                            return

                heartbeat_thread = Thread(
                    target=renew_until_stopped,
                    name=f"research-lease-{job['job_id']}",
                    daemon=True,
                )
                heartbeat_thread.start()
            try:
                if checkpoint_executor is None:
                    result = executor(job["payload"])
                else:
                    frozen_manifest = job["payload"].get("manifest_fingerprint")
                    frozen_dataset = job["payload"].get("dataset_fingerprint")
                    if (not isinstance(frozen_manifest, str) or not frozen_manifest.strip()
                            or not isinstance(frozen_dataset, str) or not frozen_dataset.strip()):
                        raise ValueError(
                            "checkpoint execution requires frozen manifest_fingerprint "
                            "and dataset_fingerprint in the job payload"
                        )
                    latest = queue.get_latest_checkpoint(job["job_id"])
                    if latest is not None:
                        checkpoint_payload = latest["payload"]
                        if (checkpoint_payload.get("manifest_fingerprint") != frozen_manifest
                                or checkpoint_payload.get("dataset_fingerprint") != frozen_dataset):
                            raise ValueError(
                                "saved checkpoint does not match the job's frozen manifest and dataset"
                            )

                    def save_progress(checkpoint_key: str, checkpoint_payload: Mapping[str, Any]):
                        if not isinstance(checkpoint_payload, Mapping):
                            raise ValueError("checkpoint payload must be a mapping")
                        if (checkpoint_payload.get("manifest_fingerprint") != frozen_manifest
                                or checkpoint_payload.get("dataset_fingerprint") != frozen_dataset):
                            raise ValueError(
                                "checkpoint payload must preserve the job's frozen manifest and dataset"
                            )
                        return queue.save_checkpoint(
                            job["job_id"], worker_id, checkpoint_key, checkpoint_payload,
                            now_utc=current_time(),
                        )

                    result = checkpoint_executor(job["payload"], latest, save_progress)
            finally:
                heartbeat_stop.set()
                if heartbeat_thread is not None:
                    heartbeat_thread.join()
            if heartbeat_errors:
                raise LeaseHeartbeatError(
                    f"research job lease heartbeat failed: {heartbeat_errors[0]}"
                ) from heartbeat_errors[0]
            if not isinstance(result, Mapping):
                raise ValueError("research executor must return a mapping")
            if (result.get("promotion_eligible") is not False
                    or result.get("deployment_authorized") is not False
                    or result.get("production_model_changed") is not False):
                raise ValueError("research executor result violated the research-only boundary")
            stored = queue.complete(
                job["job_id"], worker_id, now_utc=current_time(), result=dict(result)
            )
            completed.append({"job_id": job["job_id"], "status": stored["status"]})
        except Exception as exc:
            error = str(exc) or exc.__class__.__name__
            if isinstance(exc, LeaseHeartbeatError):
                try:
                    current_status = queue.get_job(job["job_id"])["status"]
                except Exception:
                    current_status = "unknown"
                lease_lost.append({
                    "job_id": job["job_id"], "status": current_status,
                    "error": error, "failure_recorded": False,
                    "failure_recording_error": "lease ownership could not be verified",
                })
                continue
            try:
                stored = queue.fail(
                    job["job_id"], worker_id, error, now_utc=current_time(),
                    retry_delay_seconds=retry_delay_seconds,
                )
            except Exception as record_exc:
                try:
                    current_status = queue.get_job(job["job_id"])["status"]
                except Exception:
                    current_status = "unknown"
                record_error = str(record_exc) or record_exc.__class__.__name__
                failure = {
                    "job_id": job["job_id"], "status": current_status,
                    "error": error, "failure_recorded": False,
                    "failure_recording_error": record_error,
                }
                if isinstance(record_exc, RuntimeError) and "lease" in record_error.lower():
                    lease_lost.append(failure)
                else:
                    failed.append(failure)
            else:
                failed.append({
                    "job_id": job["job_id"], "status": stored["status"],
                    "error": stored["last_error"], "failure_recorded": True,
                })
    return {
        "jobs_claimed": len(completed) + len(failed) + len(lease_lost),
        "jobs_completed": completed, "jobs_failed_or_requeued": failed,
        "jobs_lease_lost": lease_lost,
        "max_jobs": max_jobs, "scheduler_started": False,
        "data_ingestion_started": False, "promotion_authorized": False,
        "deployment_authorized": False, "production_model_changed": False,
    }
