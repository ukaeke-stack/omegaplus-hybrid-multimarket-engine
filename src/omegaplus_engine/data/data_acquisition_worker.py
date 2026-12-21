"""One-process supervisor for completed-results and fixture-statistics workers."""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import json
import os
import signal
import threading
import time

from omegaplus_engine.data.results_backfill_worker import ResultsBackfillWorker
from omegaplus_engine.data.statistics_worker import StatisticsBackfillWorker


def run_reviewed_poll_cycle(
    *, enabled: bool, client, fixture_store, snapshot_store, worker,
    now: datetime, timezone_name: str = "Africa/Lagos",
) -> dict[str, object]:
    """Refresh, snapshot, then lease-dispatch only explicitly reviewed fixtures."""
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be a boolean")
    if not enabled:
        return {"status": "disabled_by_configuration", "dispatched": 0, "skipped": 0}
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    from omegaplus_engine.data.api_football import import_fixture_observations
    from omegaplus_engine.data.reviewed_fixture_discovery import snapshot_recent_fixtures

    local_date = now.astimezone(ZoneInfo(timezone_name)).date().isoformat()
    ingestion = import_fixture_observations(
        client, fixture_store, local_date, timezone_name=timezone_name,
        retrieved_at_utc=now,
    )
    snapshot = snapshot_recent_fixtures(
        fixture_store=fixture_store, snapshot_store=snapshot_store, now=now,
    )
    outcome = worker.run_once(snapshot.candidates)
    return {
        "status": outcome.status,
        "requested_date": local_date,
        "fixtures_received": ingestion["provider_fixtures_received"],
        "observations_new": ingestion["fixture_observations_new"],
        "snapshot_id": snapshot.snapshot_id,
        "snapshot_candidates": len(snapshot.candidates),
        "dispatched": outcome.dispatched,
        "skipped": outcome.skipped,
        "error_code": outcome.error_code,
    }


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
    reviewed_polling_enabled = (
        os.getenv("OMEGAPLUS_REVIEWED_RESULT_POLLING_ENABLED", "false")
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
    reviewed_poll_interval = int(os.getenv(
        "OMEGAPLUS_REVIEWED_POLL_INTERVAL_SECONDS", "300"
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

    reviewed_poll_components = None
    if reviewed_polling_enabled:
        from omegaplus_engine.data.api_football import ApiFootballClient
        from omegaplus_engine.data.api_football_result_poller import ApiFootballFixtureResultPoller
        from omegaplus_engine.data.fixture_binding_registry import FixtureBindingRegistry
        from omegaplus_engine.data.fixture_store import CanonicalFixtureStore
        from omegaplus_engine.data.result_poll_ledger import ResultPollLedger
        from omegaplus_engine.data.reviewed_fixture_discovery import FixtureDiscoverySnapshotStore
        from omegaplus_engine.data.reviewed_result_poll_worker import ReviewedResultPollWorker

        client = ApiFootballClient()
        fixture_store = CanonicalFixtureStore(
            os.getenv("OMEGAPLUS_FIXTURE_DB", "/data/omegaplus-fixtures.sqlite")
        )
        snapshot_store = FixtureDiscoverySnapshotStore(
            os.getenv("OMEGAPLUS_FIXTURE_DISCOVERY_DB", "/data/omegaplus-discovery.sqlite")
        )
        ledger = ResultPollLedger(
            os.getenv("OMEGAPLUS_RESULT_POLL_LEDGER_DB", "/data/omegaplus-result-polls.sqlite")
        )
        bindings = FixtureBindingRegistry(
            os.getenv("OMEGAPLUS_FIXTURE_BINDINGS_DB", "/data/omegaplus-fixture-bindings.sqlite")
        )
        poller = ApiFootballFixtureResultPoller(ledger)
        poll_worker = ReviewedResultPollWorker(
            scheduler_database=os.getenv(
                "OMEGAPLUS_REVIEWED_POLL_SCHEDULER_DB",
                "/data/omegaplus-reviewed-poll-scheduler.sqlite",
            ),
            binding_registry=bindings,
            poller=poller,
            interval_seconds=reviewed_poll_interval,
            lease_seconds=int(os.getenv("OMEGAPLUS_REVIEWED_POLL_LEASE_SECONDS", "120")),
            heartbeat_interval_seconds=float(os.getenv(
                "OMEGAPLUS_REVIEWED_POLL_HEARTBEAT_SECONDS", "20"
            )),
            enabled=True,
        )
        reviewed_poll_components = (client, fixture_store, snapshot_store, poll_worker)

    stop = threading.Event()

    def request_stop(signum, frame):
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    sleep_seconds = min(
        results_interval, statistics_interval,
        reviewed_poll_interval if reviewed_polling_enabled else results_interval,
    )

    while not stop.is_set():
        results_result = results_worker.run_once()
        statistics_result = statistics_worker.run_once()
        reviewed_poll_result = {"status": "disabled_by_configuration"}
        if reviewed_poll_components is not None:
            client, fixture_store, snapshot_store, poll_worker = reviewed_poll_components
            try:
                reviewed_poll_result = run_reviewed_poll_cycle(
                    enabled=True, client=client, fixture_store=fixture_store,
                    snapshot_store=snapshot_store, worker=poll_worker,
                    now=datetime.now(timezone.utc), timezone_name=timezone_name,
                )
            except Exception as exc:
                # Emit only the exception class; provider payloads and secrets stay out of logs.
                reviewed_poll_result = {"status": "failed", "error_code": type(exc).__name__}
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
            "reviewed_result_polling": reviewed_poll_result,
        }, sort_keys=True), flush=True)
        stop.wait(sleep_seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
