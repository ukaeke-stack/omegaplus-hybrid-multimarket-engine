"""One-process supervisor for completed-results and fixture-statistics workers."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import signal
import threading
import time

from omegaplus_engine.data.results_backfill_worker import ResultsBackfillWorker
from omegaplus_engine.data.statistics_worker import StatisticsBackfillWorker
from omegaplus_engine.operations.worker_heartbeat import (
    WorkerHeartbeatEmitter,
    WorkerHeartbeatStore,
)


def main() -> int:
    match_database = os.getenv("OMEGAPLUS_MATCH_DB", "/data/omegaplus-matches.sqlite")
    statistics_database = os.getenv(
        "OMEGAPLUS_STATISTICS_DB", "/data/omegaplus-statistics.sqlite"
    )
    scheduler_database = os.getenv(
        "OMEGAPLUS_SCHEDULER_DB", "/data/omegaplus-scheduler.sqlite"
    )
    timezone_name = os.getenv("OMEGAPLUS_STATISTICS_TIMEZONE", "Africa/Lagos")
    results_enabled = (
        os.getenv("OMEGAPLUS_API_FOOTBALL_RESULTS_BACKFILL_ENABLED", "false")
        .strip().lower() in {"1", "true", "yes"}
    )
    statistics_enabled = (
        os.getenv("OMEGAPLUS_API_FOOTBALL_STATISTICS_ENABLED", "false")
        .strip().lower() in {"1", "true", "yes"}
    )
    start_date = os.getenv("OMEGAPLUS_RESULTS_BACKFILL_START_DATE", "").strip()
    if results_enabled and not start_date:
        raise SystemExit(
            "OMEGAPLUS_RESULTS_BACKFILL_START_DATE is required when results backfill is enabled."
        )
    if not start_date:
        start_date = datetime.now(timezone.utc).date().isoformat()

    results_interval = int(os.getenv(
        "OMEGAPLUS_RESULTS_BACKFILL_INTERVAL_SECONDS", "900"
    ))
    statistics_interval = int(os.getenv(
        "OMEGAPLUS_STATISTICS_INTERVAL_SECONDS", "900"
    ))
    results_worker = ResultsBackfillWorker(
        match_database=match_database,
        scheduler_database=scheduler_database,
        start_date=start_date,
        interval_seconds=results_interval,
        lease_seconds=int(os.getenv("OMEGAPLUS_RESULTS_BACKFILL_LEASE_SECONDS", "180")),
        timezone_name=os.getenv("OMEGAPLUS_RESULTS_BACKFILL_TIMEZONE", timezone_name),
        enabled=results_enabled,
    )
    statistics_worker = StatisticsBackfillWorker(
        match_database=match_database,
        statistics_database=statistics_database,
        scheduler_database=scheduler_database,
        interval_seconds=statistics_interval,
        lease_seconds=int(os.getenv("OMEGAPLUS_STATISTICS_LEASE_SECONDS", "180")),
        timezone_name=timezone_name,
        enabled=statistics_enabled,
    )

    stop = threading.Event()

    def request_stop(signum, frame):
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    sleep_seconds = min(results_interval, statistics_interval)
    heartbeat_interval = int(os.getenv("OMEGAPLUS_WORKER_HEARTBEAT_INTERVAL_SECONDS", "30"))
    heartbeat_store = WorkerHeartbeatStore(scheduler_database)
    heartbeat = WorkerHeartbeatEmitter(
        heartbeat_store,
        worker_name="data-acquisition-supervisor",
        heartbeat_interval_seconds=heartbeat_interval,
        configuration={
            "results_enabled": results_enabled,
            "statistics_enabled": statistics_enabled,
        },
    )

    try:
        heartbeat.start()
        while not stop.is_set():
            results_result = results_worker.run_once()
            statistics_result = statistics_worker.run_once()
            print(json.dumps({
                "service": "omegaplus-data-acquisition-worker",
                "results": {
                    "status": results_result.status,
                    "requested_date": results_result.requested_date,
                    "page": results_result.page,
                    "pages_total": results_result.pages_total,
                    "new": results_result.completed_results_new,
                    "reused": results_result.completed_results_reused,
                    "skipped": results_result.non_final_or_unsettled_skipped,
                    "error_code": results_result.error_code,
                },
                "statistics": {
                    "status": statistics_result.status,
                    "fixture_id": statistics_result.fixture_id,
                    "new": statistics_result.observations_new,
                    "reused": statistics_result.observations_reused,
                    "error_code": statistics_result.error_code,
                },
            }, sort_keys=True), flush=True)
            stop.wait(sleep_seconds)
        return 0
    finally:
        try:
            heartbeat.stop()
        finally:
            heartbeat_store.close()


if __name__ == "__main__":
    raise SystemExit(main())
