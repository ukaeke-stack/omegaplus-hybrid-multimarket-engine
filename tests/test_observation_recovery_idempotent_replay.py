from datetime import datetime, timedelta, timezone
import hashlib

from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.markets.discovery import DiscoveryPolicy, ProviderMarketOffer
from omegaplus_engine.markets.observation_offer_processor import ObservationOfferProcessor
from omegaplus_engine.markets.observation_recovery import process_pending_observations
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry


def test_crash_after_contract_persist_before_ledger_ack_replays_without_duplicate(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    payload = b'{"fixture_id":"fixture-77","market_id":"market-77"}'
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    market_path = tmp_path / "markets.sqlite"
    observation_id = ledger.append_observation(
        source_name="reviewed-feed",
        source_record_id="fixture-77",
        observed_at_utc=now,
        collector_version="collector/1.0",
        source_endpoint="https://feed.example/v1/markets",
        raw_payload=payload,
        response_status=200,
        approval_reference="approval-evidence-77",
        rights_review_reference="rights-evidence-77",
        authorization_valid_from_utc=now - timedelta(hours=1),
        authorization_valid_until_utc=now + timedelta(hours=1),
    )

    offer = ProviderMarketOffer(
        provider="reviewed-feed",
        external_market_id="market-77",
        event_scope="fixture:77",
        family="total_goals",
        selection_schema=("over", "under"),
        line="2.5",
        period="full_time",
        settlement_rules="official_full_time_score",
        source_authorized=True,
        data_coverage=0.95,
        settlement_reliability=0.995,
        sample_size=1200,
        source_quality=0.95,
        competition_coverage=0.8,
        usefulness=0.9,
        resource_cost=1.0,
        source_observed_at=now,
    )
    policy = DiscoveryPolicy(
        minimum_data_coverage=0.7,
        minimum_settlement_reliability=0.98,
        minimum_sample_size=500,
        minimum_source_quality=0.8,
        minimum_competition_coverage=0.3,
        maximum_resource_cost=100,
        authorized_providers=frozenset({"reviewed-feed"}),
    )
    processor = ObservationOfferProcessor(
        MarketDiscoveryRegistry(market_path),
        decoder=lambda _payload, _row: offer,
        identity_verifier=lambda row, decoded: (
            row["source_record_id"] == "fixture-77"
            and decoded.external_market_id == "market-77"
        ),
        current_authorization_verifier=lambda _row: True,
        policy=policy,
        approved_provider_ids=frozenset({"reviewed-feed"}),
    )

    crash_once = {"pending": True}

    def processor_with_crash_after_durable_write(row):
        contract_id = processor(row)
        if crash_once["pending"]:
            crash_once["pending"] = False
            raise RuntimeError("simulated process death before ledger acknowledgement")
        return contract_id

    first = process_pending_observations(
        ledger,
        processor_with_crash_after_durable_write,
        worker_id="worker-before-crash",
        clock=lambda: now,
        now_utc=now,
        lease_seconds=5,
    )
    assert first.claimed == 1
    assert first.processed == ()
    assert first.failed == ((observation_id, "RuntimeError"),)
    assert len(MarketDiscoveryRegistry(market_path).list_markets()) == 1
    assert len(MarketDiscoveryRegistry(market_path).pending_training()) == 1

    recovered_at = now + timedelta(seconds=6)
    second = process_pending_observations(
        ledger,
        processor_with_crash_after_durable_write,
        worker_id="worker-after-restart",
        clock=lambda: recovered_at,
        now_utc=recovered_at,
        lease_seconds=5,
    )
    assert second.claimed == 1
    assert second.processed == (observation_id,)
    assert second.failed == ()
    assert ledger.pending_processing() == ()

    recovered_registry = MarketDiscoveryRegistry(market_path)
    assert len(recovered_registry.list_markets()) == 1
    assert len(recovered_registry.pending_training()) == 1
    assert recovered_registry.pending_training()[0] == recovered_registry.list_markets()[0]["contract_id"]
