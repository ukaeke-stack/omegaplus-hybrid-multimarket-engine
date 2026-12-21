from datetime import datetime, timedelta, timezone
import time

import pytest

from omegaplus_engine.data.fixture_binding_registry import FixtureBindingRegistry
from omegaplus_engine.data.reviewed_poll_dispatch import DiscoveredProviderFixture
from omegaplus_engine.data.reviewed_result_poll_worker import (
    ReviewedResultPollWorker, WORKER_ID,
)

BASE = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
PROVIDER = "api-football-results-poll"


class Clock:
    def __init__(self):
        self.value = BASE
    def __call__(self):
        return self.value
    def advance(self, seconds):
        self.value += timedelta(seconds=seconds)


class FakePoller:
    def __init__(self):
        self.calls = []
    def poll_fixture(self, fixture_id, *, canonical_fixture_id=None, provenance=None):
        self.calls.append((fixture_id, canonical_fixture_id, provenance))
        return object()


def approve(registry, fixture_id):
    registry.record_decision(
        provider_id=PROVIDER, provider_fixture_id=fixture_id,
        canonical_fixture_id=f"canonical-{fixture_id}", decision="approved",
        reviewer="reviewer", provenance="manual_review",
        rationale="Fixture identity checked", decided_at=BASE,
    )


def make_worker(tmp_path, *, enabled=True, clock=None, poller=None, heartbeat=0.01):
    clock = clock or Clock()
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    poller = poller or FakePoller()
    worker = ReviewedResultPollWorker(
        scheduler_database=tmp_path / "scheduler.sqlite",
        binding_registry=registry, poller=poller, interval_seconds=1,
        lease_seconds=30, heartbeat_interval_seconds=heartbeat,
        clock=clock, enabled=enabled,
    )
    return worker, registry, poller, clock


def test_disabled_worker_does_not_claim_or_poll(tmp_path):
    worker, registry, poller, _ = make_worker(tmp_path, enabled=False)
    result = worker.run_once([DiscoveredProviderFixture(PROVIDER, "1")])
    assert result.status == "disabled_by_configuration"
    assert poller.calls == []


def test_worker_polls_only_reviewed_candidates_and_finishes_lease(tmp_path):
    worker, registry, poller, clock = make_worker(tmp_path)
    approve(registry, "1")
    result = worker.run_once([
        DiscoveredProviderFixture(
            PROVIDER, "1", "snapshot-1", 7, "sha256:" + "a" * 64
        ),
        DiscoveredProviderFixture(PROVIDER, "2"),
        DiscoveredProviderFixture("wrong-provider", "3"),
    ])
    assert result.status == "batch_processed"
    assert (result.dispatched, result.skipped) == (1, 2)
    assert poller.calls == [(
        "1", "canonical-1", {
            "discovery_snapshot_id": "snapshot-1",
            "fixture_observation_id": "7",
            "observation_fingerprint": "sha256:" + "a" * 64,
        }
    )]
    assert worker.polling.health(WORKER_ID)["lease_token"] is None


def test_second_worker_run_respects_durable_interval(tmp_path):
    worker, registry, poller, clock = make_worker(tmp_path)
    approve(registry, "1")
    candidate = [DiscoveredProviderFixture(PROVIDER, "1")]
    assert worker.run_once(candidate).status == "batch_processed"
    assert worker.run_once(candidate).status == "not_due_or_lease_held"
    assert len(poller.calls) == 1


def test_duplicate_batch_is_rejected_before_lease_or_poll(tmp_path):
    worker, _, poller, _ = make_worker(tmp_path)
    candidate = DiscoveredProviderFixture(PROVIDER, "1")
    with pytest.raises(ValueError, match="duplicate"):
        worker.run_once([candidate, candidate])
    assert poller.calls == []


def test_heartbeat_renews_lease_during_slow_poll(tmp_path):
    class SlowPoller(FakePoller):
        def poll_fixture(self, fixture_id, *, canonical_fixture_id=None, provenance=None):
            time.sleep(0.05)
            return super().poll_fixture(
                fixture_id, canonical_fixture_id=canonical_fixture_id, provenance=provenance
            )

    worker, registry, poller, _ = make_worker(
        tmp_path, poller=SlowPoller(), heartbeat=0.005
    )
    approve(registry, "1")
    renewals = []
    original = worker.polling.renew
    def tracked(*args, **kwargs):
        value = original(*args, **kwargs)
        renewals.append(True)
        return value
    worker.polling.renew = tracked
    result = worker.run_once([DiscoveredProviderFixture(PROVIDER, "1")])
    assert result.status == "batch_processed"
    assert renewals


def test_lease_loss_stops_dispatching_later_candidates(tmp_path):
    worker, registry, poller, clock = make_worker(tmp_path)
    approve(registry, "1")
    approve(registry, "2")
    original = worker.polling.owns_active_lease
    checks = 0
    def lose_after_first(provider_id, *, lease_token, now):
        nonlocal checks
        checks += 1
        return False if checks >= 2 else original(
            provider_id, lease_token=lease_token, now=now
        )
    worker.polling.owns_active_lease = lose_after_first
    result = worker.run_once([
        DiscoveredProviderFixture(PROVIDER, "1"),
        DiscoveredProviderFixture(PROVIDER, "2"),
    ])
    assert result.status == "lease_lost"
    assert result.dispatched == 1
    assert poller.calls == [("1", "canonical-1", {})]


def test_poller_exception_is_recorded_as_worker_failure(tmp_path):
    class BrokenPoller:
        def poll_fixture(self, *args, **kwargs):
            raise OSError("private endpoint details")
    worker, registry, _, _ = make_worker(tmp_path, poller=BrokenPoller())
    approve(registry, "1")
    result = worker.run_once([DiscoveredProviderFixture(PROVIDER, "1")])
    assert result.status == "failed"
    assert result.error_code == "OSError"
