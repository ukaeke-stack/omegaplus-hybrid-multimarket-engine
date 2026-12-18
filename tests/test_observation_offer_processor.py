from datetime import datetime, timedelta, timezone
import hashlib

import pytest

from omegaplus_engine.markets.discovery import DiscoveryPolicy, ProviderMarketOffer
from omegaplus_engine.markets.observation_offer_processor import (
    ObservationOfferProcessor,
    candidate_registry_authorization_verifier,
)
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry
from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.markets.observation_recovery import process_pending_observations


def _offer(provider="approved-feed", *, authorized=True):
    return ProviderMarketOffer(
        provider=provider,
        external_market_id="market-42",
        event_scope="fixture:42",
        family="total_goals",
        selection_schema=("over", "under"),
        line="2.5",
        period="full_time",
        settlement_rules="official_full_time_score",
        source_authorized=authorized,
        data_coverage=0.95,
        settlement_reliability=0.995,
        sample_size=1200,
        source_quality=0.95,
        competition_coverage=0.8,
        usefulness=0.9,
        resource_cost=1.0,
        source_observed_at=datetime(2026, 12, 18, tzinfo=timezone.utc),
    )


def _row(payload=b'{"record":"fixture-42"}'):
    now = datetime.now(timezone.utc)
    return {
        "source_name": "approved-feed",
        "source_record_id": "fixture-42",
        "raw_payload": payload,
        "payload_sha256": hashlib.sha256(payload).hexdigest(),
        "observed_at_utc": now.isoformat(),
        "source_endpoint": "https://api.approved-feed.example/v1/markets",
        "collector_version": "test-collector/1.0",
        "response_status": 200,
        "approval_reference": "approval-7",
        "rights_review_reference": "rights-7",
        "authorization_valid_from_utc": (now - timedelta(days=1)).isoformat(),
        "authorization_valid_until_utc": (now + timedelta(days=1)).isoformat(),
    }


def _processor(path, *, verifier=lambda row, offer: row["source_record_id"] == "fixture-42"):
    policy = DiscoveryPolicy(
        minimum_data_coverage=0.7,
        minimum_settlement_reliability=0.98,
        minimum_sample_size=500,
        minimum_source_quality=0.8,
        minimum_competition_coverage=0.3,
        maximum_resource_cost=100,
        authorized_providers=frozenset({"approved-feed"}),
    )
    return ObservationOfferProcessor(
        MarketDiscoveryRegistry(path),
        decoder=lambda _payload, _row: _offer(),
        identity_verifier=verifier,
        current_authorization_verifier=lambda _row: True,
        policy=policy,
        approved_provider_ids=frozenset({"approved-feed"}),
    )


def test_processor_verifies_digest_identity_and_persists_contract_and_queue(tmp_path):
    processor = _processor(tmp_path / "markets.sqlite")
    contract_id = processor(_row())
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    assert registry.list_markets(eligible_only=True)[0]["contract_id"] == contract_id
    assert registry.pending_training() == (contract_id,)


def test_replay_is_idempotent_after_registry_write_before_ledger_ack(tmp_path):
    processor = _processor(tmp_path / "markets.sqlite")
    row = _row()
    first = processor(row)
    second = processor(row)
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    assert first == second
    assert len(registry.list_markets()) == 1
    assert registry.pending_training() == (first,)


def test_processor_rejects_digest_mismatch(tmp_path):
    processor = _processor(tmp_path / "markets.sqlite")
    row = _row()
    row["raw_payload"] = b'{"record":"tampered"}'
    with pytest.raises(ValueError, match="digest_mismatch"):
        processor(row)


def test_processor_rejects_fixture_identity_mismatch(tmp_path):
    processor = _processor(
        tmp_path / "markets.sqlite",
        verifier=lambda _row, _offer: False,
    )
    with pytest.raises(ValueError, match="record_identity_mismatch"):
        processor(_row())


def test_processor_rejects_unapproved_provider_before_decoding(tmp_path):
    processor = _processor(tmp_path / "markets.sqlite")
    row = _row()
    row["source_name"] = "unknown-feed"
    with pytest.raises(PermissionError, match="provider_not_approved"):
        processor(row)



def test_processor_rejects_observation_outside_authorization_window(tmp_path):
    processor = _processor(tmp_path / "markets.sqlite")
    row = _row()
    row["authorization_valid_until_utc"] = (
        datetime.now(timezone.utc) - timedelta(seconds=1)
    ).isoformat()
    with pytest.raises(PermissionError, match="outside_authorization_window"):
        processor(row)


def test_processor_rejects_naive_capture_timestamp(tmp_path):
    processor = _processor(tmp_path / "markets.sqlite")
    row = _row()
    row["observed_at_utc"] = "2026-12-18T10:00:00"
    with pytest.raises(ValueError, match="timezone_aware"):
        processor(row)


def test_processor_rejects_non_https_endpoint(tmp_path):
    processor = _processor(tmp_path / "markets.sqlite")
    row = _row()
    row["source_endpoint"] = "http://api.approved-feed.example/markets"
    with pytest.raises(ValueError, match="must_be_https"):
        processor(row)


def test_processor_rejects_unsuccessful_http_response(tmp_path):
    processor = _processor(tmp_path / "markets.sqlite")
    row = _row()
    row["response_status"] = 503
    with pytest.raises(ValueError, match="not_successful"):
        processor(row)


def test_processor_rejects_provider_timestamp_after_local_capture(tmp_path):
    from dataclasses import replace
    offer = _offer()
    future = datetime.now(timezone.utc) + timedelta(minutes=5)
    policy = DiscoveryPolicy(
        minimum_data_coverage=0.7,
        minimum_settlement_reliability=0.98,
        minimum_sample_size=500,
        minimum_source_quality=0.8,
        minimum_competition_coverage=0.3,
        maximum_resource_cost=100,
        authorized_providers=frozenset({"approved-feed"}),
    )
    processor = ObservationOfferProcessor(
        MarketDiscoveryRegistry(tmp_path / "future.sqlite"),
        decoder=lambda _payload, _row: replace(offer, source_observed_at=future),
        identity_verifier=lambda _row, _offer: True,
        current_authorization_verifier=lambda _row: True,
        policy=policy,
        approved_provider_ids=frozenset({"approved-feed"}),
    )
    with pytest.raises(ValueError, match="timestamp_after_capture"):
        processor(_row())



def test_real_ledger_claim_flows_through_processor_before_ack(tmp_path):
    now = datetime.now(timezone.utc)
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    market_db = tmp_path / "markets.sqlite"
    payload = b'{"record":"fixture-42"}'
    observation_id = ledger.append_observation(
        source_name="approved-feed",
        source_record_id="fixture-42",
        observed_at_utc=now,
        collector_version="collector/1.0",
        source_endpoint="https://api.approved-feed.example/v1/markets",
        raw_payload=payload,
        response_status=200,
        approval_reference="approval-7",
        rights_review_reference="rights-7",
        authorization_valid_from_utc=now - timedelta(hours=1),
        authorization_valid_until_utc=now + timedelta(hours=1),
    )
    processor = _processor(market_db)
    result = process_pending_observations(
        ledger, processor, worker_id="integration-worker", clock=lambda: now
    )
    assert result.claimed == 1
    assert result.processed == (observation_id,)
    assert result.failed == ()
    assert ledger.pending_processing() == ()
    registry = MarketDiscoveryRegistry(market_db)
    assert len(registry.list_markets(eligible_only=True)) == 1
    assert len(registry.pending_training()) == 1



def test_processor_rejects_provider_revoked_after_capture(tmp_path):
    policy = DiscoveryPolicy(
        minimum_data_coverage=0.7,
        minimum_settlement_reliability=0.98,
        minimum_sample_size=500,
        minimum_source_quality=0.8,
        minimum_competition_coverage=0.3,
        maximum_resource_cost=100,
        authorized_providers=frozenset({"approved-feed"}),
    )
    processor = ObservationOfferProcessor(
        MarketDiscoveryRegistry(tmp_path / "revoked.sqlite"),
        decoder=lambda _payload, _row: _offer(),
        identity_verifier=lambda _row, _offer: True,
        current_authorization_verifier=lambda _row: False,
        policy=policy,
        approved_provider_ids=frozenset({"approved-feed"}),
    )
    with pytest.raises(PermissionError, match="not_currently_valid"):
        processor(_row())



def test_candidate_registry_verifier_requires_current_approval_and_both_evidence_refs():
    row = _row()

    class FakeCandidateRegistry:
        active = True

        def eligible_providers(self, *, purpose, now_utc):
            assert purpose == "live_capture"
            assert now_utc.tzinfo is not None
            return ("approved-feed",) if self.active else ()

        def review_history(self, provider_id):
            assert provider_id == "approved-feed"
            return ({
                "decision": "approved",
                "evidence_references": ("approval-7", "rights-7"),
                "valid_from_utc": row["authorization_valid_from_utc"],
                "valid_until_utc": row["authorization_valid_until_utc"],
            },)

    registry = FakeCandidateRegistry()
    verifier = candidate_registry_authorization_verifier(registry)
    assert verifier(row) is True
    registry.active = False
    assert verifier(row) is False


def test_candidate_registry_verifier_rejects_unmatched_rights_evidence():
    row = _row()

    class FakeCandidateRegistry:
        def eligible_providers(self, *, purpose, now_utc):
            return ("approved-feed",)

        def review_history(self, provider_id):
            return ({
                "decision": "approved",
                "evidence_references": ("approval-7", "different-rights-reference"),
                "valid_from_utc": row["authorization_valid_from_utc"],
                "valid_until_utc": row["authorization_valid_until_utc"],
            },)

    verifier = candidate_registry_authorization_verifier(FakeCandidateRegistry())
    assert verifier(row) is False


def test_processor_rejects_naive_provider_source_timestamp(tmp_path):
    from dataclasses import replace

    offer = replace(_offer(), source_observed_at=datetime(2026, 12, 18, 10, 0, 0))
    policy = DiscoveryPolicy(
        minimum_data_coverage=0.7,
        minimum_settlement_reliability=0.98,
        minimum_sample_size=500,
        minimum_source_quality=0.8,
        minimum_competition_coverage=0.3,
        maximum_resource_cost=100,
        authorized_providers=frozenset({"approved-feed"}),
    )
    processor = ObservationOfferProcessor(
        MarketDiscoveryRegistry(tmp_path / "naive-source-time.sqlite"),
        decoder=lambda _payload, _row: offer,
        identity_verifier=lambda _row, _offer: True,
        current_authorization_verifier=lambda _row: True,
        policy=policy,
        approved_provider_ids=frozenset({"approved-feed"}),
    )
    with pytest.raises(ValueError, match="source_timestamp_must_be_timezone_aware"):
        processor(_row())
