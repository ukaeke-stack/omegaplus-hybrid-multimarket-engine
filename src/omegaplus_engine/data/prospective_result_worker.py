"""Lease-controlled polling of explicitly reviewed prospective fixture bindings.

This worker does not discover fixtures or infer identity. Its candidate set is
only the exact, human-reviewed approval queue in FixtureBindingRegistry.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
import signal
import threading
import time
from pathlib import Path
import sqlite3
from typing import Callable

from omegaplus_engine.data.api_football_result_poller import (
    ApiFootballFixtureResultPoller,
    PROVIDER_ID,
)
from omegaplus_engine.data.fixture_binding_registry import FixtureBindingRegistry
from omegaplus_engine.data.result_poll_ledger import ResultPollLedger
from omegaplus_engine.markets.polling import ProviderPollingRegistry


AUTHORIZED_PROVIDERS = frozenset({PROVIDER_ID})
INTEGRITY_ERROR_CODES = frozenset({
    "invalid_json", "invalid_response_schema", "invalid_fixture_record",
    "missing_fixture_identity", "invalid_fixture_identity",
    "fixture_identity_mismatch", "invalid_fixture_status",
    "invalid_http_status", "empty_success_payload",
})


@dataclass(frozen=True, slots=True)
class ProspectiveResultWorkerResult:
    status: str
    provider_fixture_id: str | None = None
    canonical_fixture_id: str | None = None
    attempts: int = 0
    error_code: str | None = None


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("worker clock must return timezone-aware timestamps")
    return value.astimezone(timezone.utc)


class ProspectiveResultPollWorker:
    """Poll one due reviewed binding per lease interval; disabled unless opted in."""

    def __init__(
        self,
        *,
        binding_database: str | Path,
        ledger_database: str | Path,
        scheduler_database: str | Path,
        interval_seconds: int = 900,
        lease_seconds: int = 180,
        enabled: bool = False,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        poller_factory: Callable[[ResultPollLedger], ApiFootballFixtureResultPoller] | None = None,
    ) -> None:
        paths = (binding_database, ledger_database, scheduler_database)
        if any(str(path) == ":memory:" for path in paths):
            raise ValueError("worker databases must be durable file-backed SQLite")
        if isinstance(interval_seconds, bool) or not isinstance(interval_seconds, int) or interval_seconds < 1:
            raise ValueError("interval_seconds must be a positive integer")
        # A single poll can consume three 20-second HTTP attempts plus backoff.
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds < 90:
            raise ValueError("lease_seconds must be at least 90")
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be boolean")
        self.binding_database = str(binding_database)
        self.ledger_database = str(ledger_database)
        self.scheduler_database = str(scheduler_database)
        self.interval_seconds = interval_seconds
        self.lease_seconds = lease_seconds
        self.enabled = enabled
        self.clock = clock
        self.poller_factory = poller_factory or (
            lambda ledger: ApiFootballFixtureResultPoller(ledger)
        )
        self.polling = ProviderPollingRegistry(
            self.scheduler_database, lease_seconds=lease_seconds
        )
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS prospective_fixture_schedule (
                    provider_id TEXT NOT NULL,
                    provider_fixture_id TEXT NOT NULL,
                    last_selected_at_utc TEXT NOT NULL,
                    PRIMARY KEY(provider_id, provider_fixture_id)
                )
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.scheduler_database, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def _select_candidate(self, bindings):
        """Round-robin approved bindings, prioritizing never-polled fixtures."""
        if not bindings:
            return None
        with self._connect() as db:
            known = {
                row["provider_fixture_id"]: row["last_selected_at_utc"]
                for row in db.execute(
                    "SELECT provider_fixture_id, last_selected_at_utc "
                    "FROM prospective_fixture_schedule WHERE provider_id=?",
                    (PROVIDER_ID,),
                )
            }
        selected = min(
            bindings,
            key=lambda item: (
                known.get(item.provider_fixture_id, ""),
                item.provider_fixture_id,
            ),
        )
        return selected

    def _mark_selected(self, provider_fixture_id: str, now: datetime) -> None:
        with self._connect() as db:
            db.execute(
                """INSERT INTO prospective_fixture_schedule
                   (provider_id, provider_fixture_id, last_selected_at_utc)
                   VALUES (?, ?, ?)
                   ON CONFLICT(provider_id, provider_fixture_id) DO UPDATE SET
                     last_selected_at_utc=excluded.last_selected_at_utc""",
                (PROVIDER_ID, provider_fixture_id, now.isoformat()),
            )

    def run_once(self) -> ProspectiveResultWorkerResult:
        if not self.enabled:
            return ProspectiveResultWorkerResult("disabled_by_configuration")
        now = _utc(self.clock())
        self.polling.register(
            PROVIDER_ID, self.interval_seconds,
            authorized_providers=AUTHORIZED_PROVIDERS, now=now,
        )
        token = self.polling.claim_due(
            PROVIDER_ID, authorized_providers=AUTHORIZED_PROVIDERS, now=now
        )
        if token is None:
            return ProspectiveResultWorkerResult("not_due_or_lease_held")

        try:
            registry = FixtureBindingRegistry(self.binding_database)
            candidates = registry.approved_bindings(provider_id=PROVIDER_ID)
            candidate = self._select_candidate(candidates)
            if candidate is None:
                self.polling.finish(
                    PROVIDER_ID, lease_token=token, success=True,
                    now=_utc(self.clock()), actor="prospective-result-worker",
                )
                return ProspectiveResultWorkerResult("no_approved_bindings")

            # Re-read the exact binding immediately before transport. A revocation
            # between candidate selection and execution therefore fails closed.
            current = registry.approved_binding(
                provider_id=PROVIDER_ID,
                provider_fixture_id=candidate.provider_fixture_id,
            )
            if current is None or current.canonical_fixture_id != candidate.canonical_fixture_id:
                self.polling.finish(
                    PROVIDER_ID, lease_token=token, success=False,
                    now=_utc(self.clock()), error_code="binding_changed_before_poll",
                    actor="prospective-result-worker",
                )
                return ProspectiveResultWorkerResult(
                    "binding_changed_before_poll",
                    provider_fixture_id=candidate.provider_fixture_id,
                    error_code="binding_changed_before_poll",
                )

            self._mark_selected(candidate.provider_fixture_id, now)
            ledger = ResultPollLedger(self.ledger_database)
            poller = self.poller_factory(ledger)
            result = poller.poll_fixture(
                candidate.provider_fixture_id,
                canonical_fixture_id=candidate.canonical_fixture_id,
            )
            success = result.result_state != "poll_error"
            result_error_code = getattr(result, "error_code", None)
            finish_at = _utc(self.clock())
            if self.polling.owns_active_lease(
                PROVIDER_ID, lease_token=token, now=finish_at
            ):
                if result_error_code in INTEGRITY_ERROR_CODES:
                    self.polling.quarantine(
                        PROVIDER_ID, lease_token=token,
                        reason_code=result_error_code,
                        actor="prospective-result-worker", now=finish_at,
                    )
                    return ProspectiveResultWorkerResult(
                        "quarantined",
                        provider_fixture_id=candidate.provider_fixture_id,
                        canonical_fixture_id=candidate.canonical_fixture_id,
                        attempts=result.attempts, error_code=result_error_code,
                    )
                self.polling.finish(
                    PROVIDER_ID, lease_token=token, success=success,
                    now=finish_at,
                    error_code=None if success else "prospective_result_poll_error",
                    actor="prospective-result-worker",
                )
            else:
                return ProspectiveResultWorkerResult(
                    "lease_lost_after_poll",
                    provider_fixture_id=candidate.provider_fixture_id,
                    canonical_fixture_id=candidate.canonical_fixture_id,
                    attempts=result.attempts,
                    error_code="lease_lost_after_poll",
                )
            return ProspectiveResultWorkerResult(
                "polled" if success else "poll_failed",
                provider_fixture_id=candidate.provider_fixture_id,
                canonical_fixture_id=candidate.canonical_fixture_id,
                attempts=result.attempts,
                error_code=None if success else "prospective_result_poll_error",
            )
        except Exception as exc:
            finish_at = _utc(self.clock())
            if self.polling.owns_active_lease(
                PROVIDER_ID, lease_token=token, now=finish_at
            ):
                self.polling.finish(
                    PROVIDER_ID, lease_token=token, success=False,
                    now=finish_at, error_code=type(exc).__name__,
                    actor="prospective-result-worker",
                )
            return ProspectiveResultWorkerResult(
                "failed", error_code=type(exc).__name__
            )


def main() -> int:
    """Run the opt-in worker as a standalone supervised process."""
    enabled = os.getenv(
        "OMEGAPLUS_API_FOOTBALL_PROSPECTIVE_RESULTS_ENABLED", "false"
    ).strip().lower() in {"1", "true", "yes"}
    interval = int(os.getenv("OMEGAPLUS_PROSPECTIVE_RESULTS_INTERVAL_SECONDS", "900"))
    worker = ProspectiveResultPollWorker(
        binding_database=os.getenv(
            "OMEGAPLUS_FIXTURE_BINDING_DB", "omegaplus-fixture-bindings.sqlite"
        ),
        ledger_database=os.getenv(
            "OMEGAPLUS_RESULT_POLL_DB", "omegaplus-result-polls.sqlite"
        ),
        scheduler_database=os.getenv(
            "OMEGAPLUS_SCHEDULER_DB", "omegaplus-scheduler.sqlite"
        ),
        interval_seconds=interval,
        lease_seconds=int(os.getenv("OMEGAPLUS_PROSPECTIVE_RESULTS_LEASE_SECONDS", "180")),
        enabled=enabled,
    )
    stop = threading.Event()

    def request_stop(signum, frame):
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    while not stop.is_set():
        result = worker.run_once()
        print(json.dumps({
            "service": "omegaplus-prospective-result-worker",
            "status": result.status,
            "provider_fixture_id": result.provider_fixture_id,
            "canonical_fixture_id": result.canonical_fixture_id,
            "attempts": result.attempts,
            "error_code": result.error_code,
        }, sort_keys=True), flush=True)
        stop.wait(interval)


if __name__ == "__main__":
    raise SystemExit(main())
