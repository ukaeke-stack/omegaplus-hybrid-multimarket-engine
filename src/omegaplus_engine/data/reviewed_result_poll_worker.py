"""Lease-fenced orchestration for reviewed prospective result polling.

Candidate discovery is injected by the supervisor; this module never discovers
fixtures or calls a provider unless enabled and a due lease is acquired.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import threading
from pathlib import Path
from typing import Callable, Iterable

from omegaplus_engine.data.api_football_result_poller import PROVIDER_ID
from omegaplus_engine.data.fixture_binding_registry import FixtureBindingRegistry
from omegaplus_engine.data.reviewed_poll_dispatch import (
    DiscoveredProviderFixture,
    PollDispatchOutcome,
    dispatch_approved_fixture_polls,
)
from omegaplus_engine.markets.polling import ProviderPollingRegistry


WORKER_ID = "api-football-reviewed-result-poll-worker"
AUTHORIZED_WORKERS = frozenset({WORKER_ID})


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("worker clock must return timezone-aware timestamps")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class ReviewedPollWorkerResult:
    status: str
    dispatched: int = 0
    skipped: int = 0
    error_code: str | None = None


class ReviewedResultPollWorker:
    """Run one batch under the existing durable single-host provider lease.

    The caller supplies already-discovered candidates. A heartbeat renews the
    lease while a poll is in flight. After any heartbeat failure or lease loss,
    no subsequent fixture is dispatched. An in-flight HTTP attempt is bounded
    by the poller's own timeout/retry policy and may finish its append-only audit
    write; the worker never starts another request after detecting lease loss.
    """

    def __init__(
        self,
        *,
        scheduler_database: str | Path,
        binding_registry: FixtureBindingRegistry,
        poller,
        interval_seconds: int = 300,
        lease_seconds: int = 120,
        heartbeat_interval_seconds: float = 20.0,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        enabled: bool = False,
    ) -> None:
        if str(scheduler_database) == ":memory:":
            raise ValueError("scheduler database must be durable file-backed SQLite")
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a boolean")
        if isinstance(interval_seconds, bool) or not isinstance(interval_seconds, int) or interval_seconds < 1:
            raise ValueError("interval_seconds must be a positive integer")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds < 30:
            raise ValueError("lease_seconds must be at least 30")
        if (
            isinstance(heartbeat_interval_seconds, bool)
            or not isinstance(heartbeat_interval_seconds, (int, float))
            or heartbeat_interval_seconds <= 0
            or heartbeat_interval_seconds >= lease_seconds
        ):
            raise ValueError("heartbeat interval must be positive and shorter than the lease")
        self.binding_registry = binding_registry
        self.poller = poller
        self.interval_seconds = interval_seconds
        self.lease_seconds = lease_seconds
        self.heartbeat_interval_seconds = float(heartbeat_interval_seconds)
        self.clock = clock
        self.enabled = enabled
        self.polling = ProviderPollingRegistry(
            scheduler_database, lease_seconds=lease_seconds
        )

    def run_once(
        self, candidates: Iterable[DiscoveredProviderFixture]
    ) -> ReviewedPollWorkerResult:
        if not self.enabled:
            return ReviewedPollWorkerResult("disabled_by_configuration")
        batch = tuple(candidates)
        # Validate the complete batch before claiming work or starting network I/O.
        identities: set[tuple[str, str]] = set()
        for candidate in batch:
            if not isinstance(candidate, DiscoveredProviderFixture):
                raise TypeError("candidates must be DiscoveredProviderFixture values")
            if not candidate.provider_id.strip() or not candidate.provider_fixture_id.strip():
                raise ValueError("candidate provider and fixture IDs cannot be empty")
            identity = (candidate.provider_id, candidate.provider_fixture_id)
            if identity in identities:
                raise ValueError("duplicate discovered provider fixture")
            identities.add(identity)
        if not batch:
            return ReviewedPollWorkerResult("no_candidates")

        now = _utc(self.clock())
        self.polling.register(
            WORKER_ID, self.interval_seconds,
            authorized_providers=AUTHORIZED_WORKERS, now=now,
        )
        token = self.polling.claim_due(
            WORKER_ID, authorized_providers=AUTHORIZED_WORKERS, now=now
        )
        if token is None:
            return ReviewedPollWorkerResult("not_due_or_lease_held")

        heartbeat_stop = threading.Event()
        heartbeat_failures: list[BaseException] = []

        def heartbeat() -> None:
            while not heartbeat_stop.wait(self.heartbeat_interval_seconds):
                try:
                    self.polling.renew(WORKER_ID, lease_token=token, now=_utc(self.clock()))
                except BaseException as exc:
                    heartbeat_failures.append(exc)
                    heartbeat_stop.set()
                    return

        thread = threading.Thread(
            target=heartbeat, name="omegaplus-reviewed-poll-lease-heartbeat", daemon=True
        )
        thread.start()
        dispatched = skipped = 0
        failure_code = None
        try:
            for candidate in batch:
                current = _utc(self.clock())
                if heartbeat_failures or not self.polling.owns_active_lease(
                    WORKER_ID, lease_token=token, now=current
                ):
                    failure_code = "lease_lost"
                    break
                outcome: PollDispatchOutcome = dispatch_approved_fixture_polls(
                    (candidate,), enabled=True,
                    registry=self.binding_registry, poller=self.poller,
                    provider_id=PROVIDER_ID,
                )[0]
                if outcome.status == "polled":
                    dispatched += 1
                else:
                    skipped += 1
            if heartbeat_failures:
                failure_code = "lease_heartbeat_failed"
            current = _utc(self.clock())
            if self.polling.owns_active_lease(WORKER_ID, lease_token=token, now=current):
                self.polling.finish(
                    WORKER_ID, lease_token=token, success=failure_code is None,
                    now=current, error_code=failure_code,
                    actor="reviewed-result-poll-worker",
                )
            if failure_code:
                return ReviewedPollWorkerResult(
                    "lease_lost" if failure_code == "lease_lost" else "failed",
                    dispatched, skipped, failure_code,
                )
            return ReviewedPollWorkerResult("batch_processed", dispatched, skipped)
        except Exception as exc:
            failure_code = type(exc).__name__
            current = _utc(self.clock())
            if self.polling.owns_active_lease(WORKER_ID, lease_token=token, now=current):
                self.polling.finish(
                    WORKER_ID, lease_token=token, success=False,
                    now=current, error_code=failure_code,
                    actor="reviewed-result-poll-worker",
                )
            return ReviewedPollWorkerResult("failed", dispatched, skipped, failure_code)
        finally:
            heartbeat_stop.set()
            thread.join()
