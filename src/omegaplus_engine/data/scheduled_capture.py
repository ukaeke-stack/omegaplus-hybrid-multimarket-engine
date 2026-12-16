"""Durable, provider-neutral scheduled capture worker.

The worker is intentionally invoked by an external scheduler (cron/systemd/Task
Scheduler). Provider grants and endpoints are explicit configuration; secrets
are referenced only by environment-variable name.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
from typing import Any

from omegaplus_engine.data.capture_cli import _timestamp
from omegaplus_engine.data.capture_orchestration import (
    CaptureOrchestrator, CaptureRequest, ProviderCaptureGrant,
)
from omegaplus_engine.data.http_capture import UrllibCaptureProvider
from omegaplus_engine.data.observation_ledger import ObservationLedger


def _aware_now(value: datetime | None = None) -> datetime:
    result = value or datetime.now(timezone.utc)
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("scheduler clock must be timezone-aware")
    return result.astimezone(timezone.utc)


def _validate_job(job: Any, index: int) -> dict:
    if not isinstance(job, dict):
        raise ValueError(f"jobs[{index}] must be an object")
    required = (
        "job_id", "provider", "endpoint", "purpose", "allowed_hosts",
        "approval_reference", "rights_review_reference", "valid_from_utc",
        "valid_until_utc", "interval_seconds",
    )
    missing = [key for key in required if key not in job]
    if missing:
        raise ValueError(f"jobs[{index}] missing required fields: {', '.join(missing)}")
    for key in required:
        if key not in {"allowed_hosts", "interval_seconds"} and (
            not isinstance(job[key], str) or not job[key].strip()
        ):
            raise ValueError(f"jobs[{index}].{key} must be a non-empty string")
    if not isinstance(job["allowed_hosts"], list) or not job["allowed_hosts"] or any(
        not isinstance(host, str) or not host.strip() for host in job["allowed_hosts"]
    ):
        raise ValueError(f"jobs[{index}].allowed_hosts must be a non-empty string array")
    interval = job["interval_seconds"]
    if isinstance(interval, bool) or not isinstance(interval, int) or interval < 60:
        raise ValueError(f"jobs[{index}].interval_seconds must be an integer >= 60")
    for optional in ("timeout_seconds", "max_response_bytes", "retry_base_seconds", "retry_max_seconds"):
        if optional in job and (
            isinstance(job[optional], bool) or not isinstance(job[optional], int) or job[optional] <= 0
        ):
            raise ValueError(f"jobs[{index}].{optional} must be a positive integer")
    token_env = job.get("bearer_token_env")
    if token_env is not None and (
        not isinstance(token_env, str) or not token_env.isidentifier()
    ):
        raise ValueError(f"jobs[{index}].bearer_token_env must be an environment variable name")
    if job["job_id"].strip() in {"", ".", ".."} or "/" in job["job_id"]:
        raise ValueError(f"jobs[{index}].job_id must be a simple identifier")
    return job


class ScheduledCaptureWorker:
    """Run due capture jobs once, persisting cadence and retry state in SQLite."""

    def __init__(self, *, config_path: str | Path, state_path: str | Path,
                 observation_ledger_path: str | Path):
        self.config_path = Path(config_path)
        self.state_path = Path(state_path)
        self.observation_ledger_path = Path(observation_ledger_path)
        try:
            config = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("unable to read scheduler configuration JSON") from exc
        if not isinstance(config, dict) or not isinstance(config.get("jobs"), list):
            raise ValueError("scheduler configuration must contain a jobs array")
        self.jobs = [_validate_job(job, i) for i, job in enumerate(config["jobs"])]
        ids = [job["job_id"] for job in self.jobs]
        if len(ids) != len(set(ids)):
            raise ValueError("job_id values must be unique")
        if self.config_path.resolve() in {
            self.state_path.resolve(), self.observation_ledger_path.resolve()
        } or self.state_path.resolve() == self.observation_ledger_path.resolve():
            raise ValueError("config, scheduler state and observation ledger paths must be distinct")
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.observation_ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.state_path) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS capture_schedule_state (
                    job_id TEXT PRIMARY KEY,
                    next_run_utc TEXT NOT NULL,
                    consecutive_failures INTEGER NOT NULL DEFAULT 0,
                    last_attempt_utc TEXT,
                    last_success_utc TEXT,
                    last_observation_id INTEGER,
                    last_error TEXT
                )
            """)
            db.commit()

    def run_due(self, *, now: datetime | None = None) -> dict:
        instant = _aware_now(now)
        outcomes = []
        for job in self.jobs:
            outcome = self._run_job(job, instant)
            outcomes.append(outcome)
        return {
            "checked_at_utc": instant.isoformat().replace("+00:00", "Z"),
            "jobs_checked": len(outcomes),
            "due": sum(item["status"] != "not_due" for item in outcomes),
            "succeeded": sum(item["status"] == "captured" for item in outcomes),
            "failed": sum(item["status"] == "failed" for item in outcomes),
            "outcomes": outcomes,
        }

    def _run_job(self, job: dict, now: datetime) -> dict:
        job_id = job["job_id"]
        with sqlite3.connect(self.state_path) as db:
            row = db.execute(
                "SELECT next_run_utc, consecutive_failures FROM capture_schedule_state WHERE job_id=?",
                (job_id,),
            ).fetchone()
            if row is None:
                next_run = now
                failures = 0
                db.execute(
                    "INSERT INTO capture_schedule_state(job_id,next_run_utc) VALUES(?,?)",
                    (job_id, next_run.isoformat()),
                )
                db.commit()
            else:
                next_run = _timestamp(row[0], "next_run_utc")
                failures = int(row[1])
        if now < next_run:
            return {"job_id": job_id, "status": "not_due", "next_run_utc": next_run.isoformat()}
        attempted_at = now
        # The timestamp-derived ID makes a retry of the same scheduled slot recognizable.
        slot = int(next_run.timestamp())
        source_record_id = f"{job_id}-{slot}"
        try:
            grant = ProviderCaptureGrant(
                provider_name=job["provider"],
                approval_reference=job["approval_reference"],
                rights_review_reference=job["rights_review_reference"],
                allowed_hosts=frozenset(job["allowed_hosts"]),
                permitted_purposes=frozenset({job["purpose"]}),
                valid_from_utc=_timestamp(job["valid_from_utc"], "valid_from_utc"),
                valid_until_utc=_timestamp(job["valid_until_utc"], "valid_until_utc"),
            )
            provider = UrllibCaptureProvider(
                job["provider"], allowed_hosts=grant.allowed_hosts,
                bearer_token_env=job.get("bearer_token_env"),
                timeout_seconds=job.get("timeout_seconds", 20),
                max_response_bytes=job.get("max_response_bytes", 5_000_000),
            )
            ledger = ObservationLedger(self.observation_ledger_path)
            orchestrator = CaptureOrchestrator(
                ledger, collector_version="omegaplus-scheduled-capture-v1"
            )
            orchestrator.register_provider(provider, grant)
            receipt = orchestrator.capture(
                job["provider"],
                CaptureRequest(source_record_id, job["endpoint"], job["purpose"]),
            )
        except Exception as exc:
            failures += 1
            base = job.get("retry_base_seconds", 60)
            maximum = job.get("retry_max_seconds", 3600)
            delay = min(maximum, base * (2 ** min(failures - 1, 20)))
            next_attempt = now + timedelta(seconds=delay)
            # Avoid persisting possible response/credential material from exception text.
            error = type(exc).__name__ + ": capture attempt rejected or failed"
            with sqlite3.connect(self.state_path) as db:
                db.execute("""
                    UPDATE capture_schedule_state
                    SET next_run_utc=?, consecutive_failures=?, last_attempt_utc=?, last_error=?
                    WHERE job_id=?
                """, (next_attempt.isoformat(), failures, attempted_at.isoformat(), error, job_id))
                db.commit()
            return {
                "job_id": job_id, "status": "failed", "error": error,
                "consecutive_failures": failures, "retry_at_utc": next_attempt.isoformat(),
            }
        next_run = now + timedelta(seconds=job["interval_seconds"])
        with sqlite3.connect(self.state_path) as db:
            db.execute("""
                UPDATE capture_schedule_state
                SET next_run_utc=?, consecutive_failures=0, last_attempt_utc=?,
                    last_success_utc=?, last_observation_id=?, last_error=NULL
                WHERE job_id=?
            """, (
                next_run.isoformat(), attempted_at.isoformat(), receipt.observed_at_utc.isoformat(),
                receipt.observation_id, job_id,
            ))
            db.commit()
        return {
            "job_id": job_id, "status": "captured",
            "observation_id": receipt.observation_id,
            "payload_sha256": receipt.payload_sha256,
            "response_status": receipt.response_status,
            "next_run_utc": next_run.isoformat(),
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="omegaplus-capture-scheduler",
        description="Run due authorized provider captures; invoke periodically from an OS scheduler.",
    )
    parser.add_argument("--config", required=True, help="Operator-reviewed provider job configuration JSON")
    parser.add_argument("--state", required=True, help="Persistent scheduler state SQLite file")
    parser.add_argument("--ledger", required=True, help="Append-only raw observation ledger SQLite file")
    args = parser.parse_args(argv)
    try:
        result = ScheduledCaptureWorker(
            config_path=args.config, state_path=args.state,
            observation_ledger_path=args.ledger,
        ).run_due()
    except (OSError, ValueError, TypeError, RuntimeError, PermissionError, sqlite3.Error) as exc:
        parser.exit(2, f"Scheduler failed: {type(exc).__name__}: {exc}\n")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
