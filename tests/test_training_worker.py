from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.markets.discovery import DiscoveryPolicy, ProviderMarketOffer
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry
from omegaplus_engine.markets.service import run_discovery_cycle
from omegaplus_engine.markets.training_handoff import SQLiteTrainingInbox
from omegaplus_engine.markets.training_worker import (
    SQLiteTrainingWorker, TrainingLeaseLost,
)


def _market(tmp_path):
    offer = ProviderMarketOffer(
        provider="licensed-feed", external_market_id="total-2.5",
        event_scope="match", family="goals_total",
        selection_schema=("over", "under"), line="2.5", period="regulation",
        settlement_rules="90 minutes only", source_authorized=True,
        data_coverage=.9, settlement_reliability=.99, sample_size=900,
        source_quality=.9, competition_coverage=.7, usefulness=.8, resource_cost=5,
    )
    class Adapter:
        provider_id = "licensed-feed"
        def fetch_market_offers(self):
            return [offer]
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    run_discovery_cycle(
        [Adapter()], registry,
        policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
    )
    market = registry.pending_training_markets()[0]
    SQLiteTrainingInbox(tmp_path / "inbox.sqlite").accept(market)
    return market.contract_id


def test_claim_completion_receipt_survives_restart(tmp_path):
    from omegaplus_engine.markets.training_handoff import training_job_idempotency_key
    contract = _market(tmp_path)
    worker = SQLiteTrainingWorker(tmp_path / "inbox.sqlite")
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    claim = worker.claim_next("worker-a", now=now)
    assert claim is not None and claim.contract_id == contract
    assert worker.complete(claim, now=now + timedelta(seconds=1)) is True
    restarted = SQLiteTrainingWorker(tmp_path / "inbox.sqlite")
    assert restarted.get_job(training_job_idempotency_key(contract))["status"] == "completed"
    assert restarted.complete(claim, now=now + timedelta(seconds=2)) is False
    assert [e["event_type"] for e in restarted.list_events(claim.idempotency_key)] == [
        "claimed", "completed"
    ]


def test_expired_lease_reclaimed_and_stale_worker_cannot_complete(tmp_path):
    contract = _market(tmp_path)
    worker = SQLiteTrainingWorker(tmp_path / "inbox.sqlite")
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    old = worker.claim_next("worker-old", now=now, lease_seconds=10)
    new = worker.claim_next("worker-new", now=now + timedelta(seconds=11))
    assert old and new and old.contract_id == new.contract_id == contract
    assert new.attempt == old.attempt + 1
    with pytest.raises(TrainingLeaseLost):
        worker.complete(old, now=now + timedelta(seconds=12))
    assert worker.complete(new, now=now + timedelta(seconds=12)) is True


def test_retryable_and_permanent_failures_are_classified(tmp_path):
    contract = _market(tmp_path)
    worker = SQLiteTrainingWorker(tmp_path / "inbox.sqlite")
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    first = worker.claim_next("worker-a", now=now)
    assert first and first.contract_id == contract
    assert worker.fail(first, now=now + timedelta(seconds=1),
                       failure_code="TEMPORARY_PROVIDER_ERROR", retryable=True) == "pending"
    second = worker.claim_next("worker-b", now=now + timedelta(seconds=2))
    assert second and second.attempt == 2
    assert worker.fail(second, now=now + timedelta(seconds=3),
                       failure_code="INVALID_TRAINING_INPUT", retryable=False) == "dead_letter"
    assert worker.get_job(first.idempotency_key)["status"] == "dead_letter"


def test_attempt_limit_dead_letters_expired_worker_lease(tmp_path):
    _market(tmp_path)
    worker = SQLiteTrainingWorker(tmp_path / "inbox.sqlite")
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    claim = worker.claim_next("worker-a", now=now, lease_seconds=1, max_attempts=1)
    assert claim
    assert worker.claim_next("worker-b", now=now + timedelta(seconds=2),
                             max_attempts=1) is None
    assert worker.get_job(claim.idempotency_key)["status"] == "dead_letter"
    assert worker.list_events(claim.idempotency_key)[-1]["failure_code"] == "LEASE_EXHAUSTED"


def test_concurrent_claimers_cannot_claim_same_job(tmp_path):
    _market(tmp_path)
    db_path = tmp_path / "inbox.sqlite"
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    def claim(worker_id):
        return SQLiteTrainingWorker(db_path).claim_next(worker_id, now=now)
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(claim, ["worker-a", "worker-b"]))
    assert sum(item is not None for item in claims) == 1


def test_naive_clock_and_expired_completion_are_rejected(tmp_path):
    _market(tmp_path)
    worker = SQLiteTrainingWorker(tmp_path / "inbox.sqlite")
    with pytest.raises(ValueError):
        worker.claim_next("worker-a", now=datetime(2026, 12, 18, 12))
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    claim = worker.claim_next("worker-a", now=now, lease_seconds=1)
    assert claim
    with pytest.raises(TrainingLeaseLost):
        worker.complete(claim, now=now + timedelta(seconds=2))


def test_active_worker_can_renew_lease_and_stale_worker_cannot(tmp_path):
    _market(tmp_path)
    worker = SQLiteTrainingWorker(tmp_path / "inbox.sqlite")
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    old = worker.claim_next("worker-a", now=now, lease_seconds=5)
    assert old
    renewed_until = worker.renew(
        old, now=now + timedelta(seconds=3), lease_seconds=20
    )
    assert renewed_until == now + timedelta(seconds=23)
    # The original expiry has passed, but the renewed lease is still current.
    assert worker.complete(old, now=now + timedelta(seconds=6)) is True
    assert worker.list_events(old.idempotency_key)[-2]["event_type"] == "lease_renewed"


def test_expired_or_stale_worker_cannot_renew(tmp_path):
    _market(tmp_path)
    worker = SQLiteTrainingWorker(tmp_path / "inbox.sqlite")
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    old = worker.claim_next("worker-old", now=now, lease_seconds=2)
    assert old
    with pytest.raises(TrainingLeaseLost):
        worker.renew(old, now=now + timedelta(seconds=3), lease_seconds=10)
    new = worker.claim_next("worker-new", now=now + timedelta(seconds=3))
    assert new
    with pytest.raises(TrainingLeaseLost):
        worker.renew(old, now=now + timedelta(seconds=4), lease_seconds=10)
