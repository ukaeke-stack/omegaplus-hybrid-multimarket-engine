from datetime import datetime, timedelta, timezone
import hashlib

from omegaplus_engine.data.observation_contract_processor import ObservationContractProcessor
from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.markets.discovery import DiscoveredMarket, ProviderMarketOffer
from omegaplus_engine.markets.recovery_cycle import run_recovery_cycle
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry
from omegaplus_engine.markets.training_handoff import SQLiteTrainingInbox


NOW = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
PAYLOAD = b'{"fixture_id":"fixture-99"}'


def canonical_market():
    offer = ProviderMarketOffer(
        provider="approved-provider",
        external_market_id="market-99",
        event_scope="fixture-99",
        family="total_goals",
        selection_schema=("over", "under"),
        line="2.5",
        period="full_time",
        settlement_rules="official full time score",
        source_authorized=True,
        data_coverage=0.95,
        settlement_reliability=0.995,
        sample_size=1500,
        source_quality=0.95,
        competition_coverage=0.8,
        usefulness=0.9,
        resource_cost=1.0,
        source_observed_at=NOW,
    )
    return DiscoveredMarket(
        contract_id="market-99",
        canonical_contract='{"family":"total_goals","line":"2.5"}',
        offers=(offer,),
        score=0.95,
        eligible=True,
        rejection_reasons=(),
    )


def test_recovery_cycle_moves_captured_observation_to_durable_training_inbox(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    registry = MarketDiscoveryRegistry(tmp_path / "discovery.sqlite")
    inbox = SQLiteTrainingInbox(tmp_path / "training-inbox.sqlite")
    ledger.append_observation(
        source_name="approved-provider",
        source_record_id="fixture-99",
        observed_at_utc=NOW,
        collector_version="recovery-test/1",
        source_endpoint="https://feed.example.test/fixtures/99",
        raw_payload=PAYLOAD,
        approval_reference="approval-99",
        rights_review_reference="rights-99",
        authorization_valid_from_utc=NOW - timedelta(minutes=1),
        authorization_valid_until_utc=NOW + timedelta(days=1),
    )
    processor = ObservationContractProcessor(
        registry, lambda _observation: canonical_market()
    )

    result = run_recovery_cycle(
        ledger, registry, inbox, processor,
        worker_id="recovery-supervisor",
        now_utc=NOW,
        clock=lambda: NOW + timedelta(seconds=1),
    )

    assert result.observations.processed == 1
    assert result.training_handoffs.newly_accepted == 1
    assert result.training_handoffs.producer_acknowledged == 1
    assert ledger.pending_processing() == ()
    jobs = inbox.list_jobs(status="pending")
    assert len(jobs) == 1
    assert jobs[0]["contract_id"] == "market-99"
    assert jobs[0]["payload_sha256"] == hashlib.sha256(
        jobs[0]["payload_json"].encode("utf-8")
    ).hexdigest()


def test_recovery_cycle_is_safe_to_repeat_after_success(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    registry = MarketDiscoveryRegistry(tmp_path / "discovery.sqlite")
    inbox = SQLiteTrainingInbox(tmp_path / "training-inbox.sqlite")
    ledger.append_observation(
        source_name="approved-provider",
        source_record_id="fixture-99",
        observed_at_utc=NOW,
        collector_version="recovery-test/1",
        source_endpoint="https://feed.example.test/fixtures/99",
        raw_payload=PAYLOAD,
        approval_reference="approval-99",
        rights_review_reference="rights-99",
        authorization_valid_from_utc=NOW - timedelta(minutes=1),
        authorization_valid_until_utc=NOW + timedelta(days=1),
    )
    processor = ObservationContractProcessor(
        registry, lambda _observation: canonical_market()
    )

    first = run_recovery_cycle(
        ledger, registry, inbox, processor,
        worker_id="recovery-supervisor",
        now_utc=NOW,
        clock=lambda: NOW + timedelta(seconds=1),
    )
    second = run_recovery_cycle(
        ledger, registry, inbox, processor,
        worker_id="recovery-supervisor",
        now_utc=NOW + timedelta(seconds=2),
        clock=lambda: NOW + timedelta(seconds=3),
    )

    assert first.training_handoffs.newly_accepted == 1
    assert second.observations.claimed == 0
    assert second.training_handoffs.examined == 0
    assert len(inbox.list_jobs()) == 1
