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
from omegaplus_engine.data.prospective_result_worker import ProspectiveResultPollWorker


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
    prospective_enabled = (
        os.getenv("OMEGAPLUS_API_FOOTBALL_PROSPECTIVE_RESULTS_ENABLED", "false")
        .strip().lower() in {"1", "true", "yes"}
    )
    prospective_interval = int(os.getenv(
        "OMEGAPLUS_PROSPECTIVE_RESULTS_INTERVAL_SECONDS", "900"
    ))
    prospective_worker = ProspectiveResultPollWorker(
        binding_database=os.getenv(
            "OMEGAPLUS_FIXTURE_BINDING_DB", "/data/omegaplus-fixture-bindings.sqlite"
        ),
        ledger_database=os.getenv(
            "OMEGAPLUS_RESULT_POLL_DB", "/data/omegaplus-result-polls.sqlite"
        ),
        scheduler_database=scheduler_database,
        interval_seconds=prospective_interval,
        lease_seconds=int(os.getenv("OMEGAPLUS_PROSPECTIVE_RESULTS_LEASE_SECONDS", "180")),
        enabled=prospective_enabled,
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
    sleep_seconds = min(results_interval, statistics_interval, prospective_interval)

    while not stop.is_set():
        results_result = results_worker.run_once()
        statistics_result = statistics_worker.run_once()
        prospective_result = prospective_worker.run_once()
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
            "prospective_results": {
                "status": prospective_result.status,
                "provider_fixture_id": prospective_result.provider_fixture_id,
                "canonical_fixture_id": prospective_result.canonical_fixture_id,
                "attempts": prospective_result.attempts,
                "error_code": prospective_result.error_code,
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


if __name__ == "__main__":
    raise SystemExit(main())
