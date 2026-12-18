from datetime import datetime, timedelta, timezone
import hashlib

import pytest

from omegaplus_engine.data.observation_contract_processor import (
    ObservationContractProcessor,
    ObservationContractRejected,
)
from omegaplus_engine.data.observation_ledger import (
    ObservationLedger,
    process_pending_observations,
)
from omegaplus_engine.markets.discovery import DiscoveredMarket, ProviderMarketOffer
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry


NOW = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
PAYLOAD = b'{"fixture_id":"fixture-42","market":"total-goals"}'


def observation(**overrides):
    row = {
        "source_name": "approved-provider",
        "source_record_id": "fixture-42",
        "observed_at_utc": NOW.isoformat(),
        "payload_sha256": hashlib.sha256(PAYLOAD).hexdigest(),
        "raw_payload": PAYLOAD,
        "approval_reference": "approval-42",
        "rights_review_reference": "rights-42",
        "authorization_valid_from_utc": (NOW - timedelta(minutes=1)).isoformat(),
        "authorization_valid_until_utc": (NOW + timedelta(days=1)).isoformat(),
    }
    row.update(overrides)
    return row


def market():
    offer = ProviderMarketOffer(
        provider="approved-provider",
        external_market_id="total-goals-42",
        event_scope="fixture-42",
        family="total_goals",
        selection_schema=("over", "under"),
        line="2.5",
        period="full_time",
        settlement_rules="official full time score",
        source_authorized=True,
        data_coverage=0.9,
        settlement_reliability=0.99,
        sample_size=1000,
        source_quality=0.9,
        competition_coverage=0.8,
        usefulness=0.9,
        resource_cost=1.0,
        source_observed_at=NOW,
    )
    return DiscoveredMarket(
        contract_id="market-fixture-42",
        canonical_contract='{"family":"total_goals","line":"2.5"}',
        offers=(offer,),
        score=0.9,
        eligible=True,
        rejection_reasons=(),
    )


def test_processor_persists_contract_and_eligible_queue_before_return(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "discovery.sqlite")
    calls = []
    processor = ObservationContractProcessor(
        registry, lambda row: calls.append(row["payload_sha256"]) or market()
    )

    assert processor(observation()) == "market-fixture-42"
    assert processor(observation()) == "market-fixture-42"

    assert calls == [hashlib.sha256(PAYLOAD).hexdigest()] * 2
    assert registry.pending_training() == ("market-fixture-42",)
    assert len(registry.pending_training_markets()) == 1


def test_processor_rejects_tampered_captured_payload(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "discovery.sqlite")
    processor = ObservationContractProcessor(registry, lambda _row: market())

    with pytest.raises(ObservationContractRejected, match="digest"):
        processor(observation(raw_payload=b'{"tampered":true}'))

    assert registry.pending_training() == ()


def test_processor_rejects_expired_or_not_yet_valid_authorization(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "discovery.sqlite")
    processor = ObservationContractProcessor(registry, lambda _row: market())

    with pytest.raises(ObservationContractRejected, match="outside"):
        processor(observation(
            authorization_valid_until_utc=(NOW - timedelta(seconds=1)).isoformat()
        ))

    with pytest.raises(ObservationContractRejected, match="outside"):
        processor(observation(
            authorization_valid_from_utc=(NOW + timedelta(seconds=1)).isoformat()
        ))

    assert registry.pending_training() == ()


def test_processor_requires_matching_authorized_provider_offer(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "discovery.sqlite")
    wrong_market = market()
    wrong_offer = ProviderMarketOffer(
        **{
            **{
                field: getattr(wrong_market.offers[0], field)
                for field in wrong_market.offers[0].__dataclass_fields__
            },
            "provider": "different-provider",
        }
    )
    wrong_market = DiscoveredMarket(
        contract_id=wrong_market.contract_id,
        canonical_contract=wrong_market.canonical_contract,
        offers=(wrong_offer,),
        score=wrong_market.score,
        eligible=wrong_market.eligible,
        rejection_reasons=wrong_market.rejection_reasons,
    )
    processor = ObservationContractProcessor(registry, lambda _row: wrong_market)

    with pytest.raises(ObservationContractRejected, match="authorized offer"):
        processor(observation())

    assert registry.pending_training() == ()



def test_crash_after_registry_commit_replays_without_duplicate_contract_or_job(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "discovery.sqlite")
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    ledger.append_observation(
        source_name="approved-provider",
        source_record_id="fixture-42",
        observed_at_utc=NOW,
        collector_version="processor-test/1",
        source_endpoint="https://feed.example.test/fixtures/42",
        raw_payload=PAYLOAD,
        approval_reference="approval-42",
        rights_review_reference="rights-42",
        authorization_valid_from_utc=NOW - timedelta(minutes=1),
        authorization_valid_until_utc=NOW + timedelta(days=1),
    )
    processor = ObservationContractProcessor(registry, lambda _row: market())

    # Simulate a crash window: contract and training queue commit, but the
    # observation lease expires before the worker can acknowledge it.
    first = process_pending_observations(
        ledger, processor, worker_id="worker-a", now_utc=NOW,
        lease_seconds=120, clock=lambda: NOW + timedelta(seconds=121),
    )
    assert first.lease_lost == 1
    assert registry.pending_training() == ("market-fixture-42",)

    restarted_ledger = ObservationLedger(tmp_path / "observations.sqlite")
    second = process_pending_observations(
        restarted_ledger, processor, worker_id="worker-b",
        now_utc=NOW + timedelta(seconds=121),
        lease_seconds=120, clock=lambda: NOW + timedelta(seconds=122),
    )
    assert second.processed == 1
    assert second.lease_lost == 0
    assert restarted_ledger.pending_processing() == ()
    assert registry.pending_training() == ("market-fixture-42",)
    assert len(registry.pending_training_markets()) == 1
