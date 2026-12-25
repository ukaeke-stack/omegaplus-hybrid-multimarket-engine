from datetime import datetime, timedelta, timezone
from dataclasses import replace

from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.data.provider_authorization import ProviderAuthorization
from omegaplus_engine.markets.capture import (
    ProviderMarketSnapshot,
    ProviderObservationBatch,
    ProviderObservationRecord,
    capture_provider_observation_batch,
)
from omegaplus_engine.markets.discovery import DiscoveryPolicy, ProviderMarketOffer
from omegaplus_engine.markets.polling import ProviderPollingRegistry
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry
from omegaplus_engine.markets.service import run_scheduled_discovery_cycle


def test_stale_snapshot_is_quarantined_before_any_evidence_is_persisted(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    stale_timestamp = now - timedelta(hours=1)
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    polling = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    discovery = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    authorization = ProviderAuthorization(
        source_name="approved-feed",
        approval_reference="approval:wp57",
        rights_review_reference="rights-review:wp57",
        terms_version="synthetic-test-terms",
        effective_from_utc=now - timedelta(minutes=5),
        effective_until_utc=now + timedelta(hours=1),
        approved_competitions=frozenset({"Example League"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="test-reviewer",
        reviewed_at_utc=now - timedelta(minutes=6),
    )
    raw = b'{"markets":[{"id":"market-1","observed_at":"stale"}]}'

    offer = ProviderMarketOffer(
        provider="approved-feed",
        external_market_id="market-1",
        event_scope="match",
        family="goals_total",
        selection_schema=("over", "under"),
        line="2.5",
        period="regulation",
        settlement_rules="90 minutes only",
        source_authorized=True,
        data_coverage=0.9,
        settlement_reliability=0.99,
        sample_size=900,
        source_quality=0.9,
        competition_coverage=0.7,
        usefulness=0.8,
        resource_cost=5,
        source_observed_at=stale_timestamp,
    )

    class Adapter:
        provider_id = "approved-feed"

        def fetch_market_snapshot(self, *, timeout_seconds):
            assert timeout_seconds == 20.0
            return ProviderMarketSnapshot(
                (offer,),
                ProviderObservationBatch(
                    provider_id="approved-feed",
                    source_endpoint="https://feed.example.test/markets",
                    observed_at_utc=now,
                    raw_payload=raw,
                    records=(ProviderObservationRecord("market-1", competition="Example League"),),
                    collector_version="wp57-test",
                    response_status=200,
                    response_headers={"content-type": "application/json"},
                ),
            )

    result = run_scheduled_discovery_cycle(
        [Adapter()],
        discovery,
        polling,
        now=now,
        intervals_seconds={"approved-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=frozenset({"approved-feed"})),
        observation_ledger=ledger,
        capture_authorizations={"approved-feed": authorization},
        max_offer_age_seconds=300,
        clock=lambda: now,
    )

    assert result.discoveries == ()
    assert result.polled_providers == ()
    assert result.quarantined_providers == ("approved-feed",)
    assert len(result.failures) == 1
    assert result.failures[0].error_code == "ValueError"
    assert result.failures[0].disposition == "quarantine"
    assert ledger.observations_as_of(now) == []
    assert discovery.list_markets() == ()
    assert polling.health("approved-feed")["quarantine_reason"] == "ValueError"


def test_capture_persists_only_with_competition_scoped_shared_authorization(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    ledger = ObservationLedger(tmp_path / "authorized-capture.sqlite")
    authorization = ProviderAuthorization(
        source_name="approved-feed", approval_reference="approval:capture",
        rights_review_reference="review:capture", terms_version="terms-v1",
        effective_from_utc=now - timedelta(minutes=1),
        effective_until_utc=now + timedelta(hours=1),
        approved_competitions=frozenset({"NPFL"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="reviewer-1", reviewed_at_utc=now - timedelta(minutes=2),
    )
    batch = ProviderObservationBatch(
        provider_id="approved-feed", source_endpoint="https://feed.example.test/markets",
        observed_at_utc=now, raw_payload=b'{"markets":[{"id":"market-1"}]}',
        records=(ProviderObservationRecord("market-1", competition="NPFL"),),
        collector_version="capture-test", response_status=200,
        response_headers={"content-type": "application/json"},
    )

    ids = capture_provider_observation_batch(
        batch, ledger, authorization=authorization,
        authorized_providers=frozenset({"approved-feed"}), captured_at_utc=now,
    )

    assert len(ids) == 1
    row = ledger.observations_as_of(now)[0]
    assert row["approval_reference"] == "approval:capture"
    assert row["rights_review_reference"] == "review:capture"


def test_capture_rejects_unapproved_competition_without_ledger_write(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    ledger = ObservationLedger(tmp_path / "unauthorized-capture.sqlite")
    authorization = ProviderAuthorization(
        source_name="approved-feed", approval_reference="approval:capture",
        rights_review_reference="review:capture", terms_version="terms-v1",
        effective_from_utc=now - timedelta(minutes=1),
        effective_until_utc=now + timedelta(hours=1),
        approved_competitions=frozenset({"NPFL"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="reviewer-1", reviewed_at_utc=now - timedelta(minutes=2),
    )
    batch = ProviderObservationBatch(
        provider_id="approved-feed", source_endpoint="https://feed.example.test/markets",
        observed_at_utc=now, raw_payload=b'{"markets":[{"id":"market-1"}]}',
        records=(ProviderObservationRecord("market-1", competition="Unapproved League"),),
        collector_version="capture-test", response_status=200,
        response_headers={"content-type": "application/json"},
    )

    import pytest
    with pytest.raises(PermissionError, match="outside the approved rights scope"):
        capture_provider_observation_batch(
            batch, ledger, authorization=authorization,
            authorized_providers=frozenset({"approved-feed"}), captured_at_utc=now,
        )
    assert ledger.observations_as_of(now) == []


def test_capture_batch_rejects_malformed_record_and_http_status_types():
    import pytest
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with pytest.raises(ValueError, match="source_record_id"):
        ProviderObservationRecord(42, competition="NPFL")
    with pytest.raises(ValueError, match="competition"):
        ProviderObservationRecord("market-1", competition=" ")

    with pytest.raises(ValueError, match="response_status"):
        ProviderObservationBatch(
            provider_id="approved-feed", source_endpoint="https://feed.example.test/markets",
            observed_at_utc=now, raw_payload=b'{"markets":[]}',
            records=(ProviderObservationRecord("market-1", competition="NPFL"),),
            collector_version="capture-test", response_status=True,
            response_headers={"content-type": "application/json"},
        )
    with pytest.raises(TypeError, match="ProviderObservationRecord"):
        ProviderObservationBatch(
            provider_id="approved-feed", source_endpoint="https://feed.example.test/markets",
            observed_at_utc=now, raw_payload=b'{"markets":[]}',
            records=("market-1",), collector_version="capture-test",
            response_status=200, response_headers={"content-type": "application/json"},
        )


def test_scheduled_training_requires_separate_model_training_rights(tmp_path):
    import pytest
    from omegaplus_engine.markets.service import run_scheduled_discovery_cycle

    for purpose_allowed in (False, True):
        case_dir = tmp_path / ("allowed" if purpose_allowed else "collection-only")
        case_dir.mkdir()
        now = datetime.now(timezone.utc).replace(microsecond=0)
        ledger = ObservationLedger(case_dir / "observations.sqlite")
        polling = ProviderPollingRegistry(case_dir / "polling.sqlite")
        discovery = MarketDiscoveryRegistry(case_dir / "markets.sqlite")
        purposes = {"collection", "retention"}
        if purpose_allowed:
            purposes.add("model_training")
        authorization = ProviderAuthorization(
            source_name="approved-feed", approval_reference="approval:training",
            rights_review_reference="review:training", terms_version="terms-v1",
            effective_from_utc=now - timedelta(minutes=1),
            effective_until_utc=now + timedelta(hours=1),
            approved_competitions=frozenset({"NPFL"}),
            permitted_purposes=frozenset(purposes), reviewer_id="reviewer-1",
            reviewed_at_utc=now - timedelta(minutes=2),
        )
        offer = ProviderMarketOffer(
            provider="approved-feed", external_market_id="market-1",
            event_scope="match", family="goals_total", selection_schema=("over", "under"),
            line="2.5", period="regulation", settlement_rules="90 minutes only",
            source_authorized=True, data_coverage=0.9, settlement_reliability=0.99,
            sample_size=900, source_quality=0.9, competition_coverage=0.8,
            usefulness=0.9, resource_cost=1.0, source_observed_at=now,
        )

        class Adapter:
            provider_id = "approved-feed"

            def fetch_market_snapshot(self, *, timeout_seconds):
                return ProviderMarketSnapshot(
                    (offer,), ProviderObservationBatch(
                        provider_id="approved-feed",
                        source_endpoint="https://feed.example.test/markets",
                        observed_at_utc=now, raw_payload=b'{"markets":[{"id":"market-1"}]}',
                        records=(ProviderObservationRecord("market-1", competition="NPFL"),),
                        collector_version="training-rights-test", response_status=200,
                        response_headers={"content-type": "application/json"},
                    ),
                )

        dispatched = []
        result = run_scheduled_discovery_cycle(
            [Adapter()], discovery, polling, now=now,
            intervals_seconds={"approved-feed": 60},
            policy=DiscoveryPolicy(authorized_providers=frozenset({"approved-feed"})),
            training_dispatch=dispatched.append, observation_ledger=ledger,
            capture_authorizations={"approved-feed": authorization},
            clock=lambda: now,
        )

        assert len(result.discoveries) == 1
        if purpose_allowed:
            assert len(dispatched) == 1
            assert len(discovery.pending_training()) == 0
        else:
            assert dispatched == []
            assert discovery.pending_training() == ()
