"""One-shot supervisor cycle for externally scheduled safety workers.

Invoke this command from an external scheduler (systemd timer, Kubernetes
CronJob, managed task scheduler, etc.). It deliberately does not daemonize,
sleep, or create its own schedule.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import sys

from .market_eligibility import MarketEligibilityRegistry
from .safety_operations import SafetyOperationOutbox
from .safety_worker import SafetyOperationWorker


class SafetySupervisor:
    """Emit lifecycle heartbeats around exactly one worker invocation."""

    def __init__(self, worker: SafetyOperationWorker) -> None:
        self.worker = worker

    def run_once(self, *, now: datetime | None = None) -> dict:
        timestamp = now or datetime.now(timezone.utc)
        self.worker.heartbeat(
            now=timestamp, status="active", detail={"phase": "cycle_started"},
        )
        try:
            result = self.worker.process_one(now=timestamp)
        except Exception as error:
            try:
                self.worker.heartbeat(
                    now=datetime.now(timezone.utc),
                    status="degraded",
                    detail={
                        "phase": "cycle_failed",
                        "error_type": type(error).__name__,
                        "error": str(error)[:1000],
                    },
                )
            except Exception as heartbeat_error:
                error.add_note(
                    "Unable to persist degraded heartbeat: "
                    f"{type(heartbeat_error).__name__}: {heartbeat_error}"
                )
            raise

        self.worker.heartbeat(
            now=datetime.now(timezone.utc),
            status="idle",
            detail={
                "phase": "cycle_completed",
                "result": result.get("status", "unknown"),
                "operation_id": result.get("operation_id"),
            },
        )
        return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run one OMEGAPLUS safety-operation worker cycle."
    )
    parser.add_argument("--database", required=True, help="Eligibility/outbox SQLite database path.")
    parser.add_argument("--worker-id", required=True, help="Stable identifier for this worker instance.")
    parser.add_argument("--lease-seconds", type=float, default=30.0)
    args = parser.parse_args(argv)

    registry = None
    try:
        registry = MarketEligibilityRegistry(args.database)
        outbox = SafetyOperationOutbox(registry)
        worker = SafetyOperationWorker(
            outbox, worker_id=args.worker_id, lease_seconds=args.lease_seconds,
        )
        result = SafetySupervisor(worker).run_once()
        print(json.dumps(result, sort_keys=True, default=str))
        return 0
    except Exception as error:
        print(
            json.dumps({
                "status": "error",
                "error_type": type(error).__name__,
                "error": str(error),
            }, sort_keys=True),
            file=sys.stderr,
        )
        return 1
    finally:
        if registry is not None:
            registry.close()


if __name__ == "__main__":
    raise SystemExit(main())
