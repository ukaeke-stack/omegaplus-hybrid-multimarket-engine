from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib

from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.markets.capture import (
    CaptureAuthorization,
    ProviderMarketSnapshot,
    ProviderObservationBatch,
    ProviderObservationRecord,
)
from omegaplus_engine.markets.discovery import DiscoveryPolicy, ProviderMarketOffer
from omegaplus_engine.markets.http_adapter import HTTPSJSONMarketFeedAdapter
from omegaplus_engine.markets.http_transport import ProviderHTTPError, ProviderJSONResponse
from omegaplus_engine.markets.polling import ProviderPollingRegistry
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry
from omegaplus_engine.markets.service import run_scheduled_discovery_cycle


def test_scheduled_https_poll_retries_then_captures_only_successful_evidence(tmp_path):
    current = [datetime(2026, 12, 18, 7, 0, tzinfo=timezone.utc)]
    raw = b'{ "markets" : [{"id":"market-123","state":"active"}] }'
    envelope = ProviderJSONResponse(
        payload={"markets": [{"id": "market-123", "state": "active"}]},
        raw_body=raw,
        status_code=200,
        headers=(("Content-Type", "application/json"),),
    )
    fetch_calls = []

    def fetch(url, **kwargs):
        fetch_calls.append((url, kwargs["timeout_seconds"]))
        if len(fetch_calls) == 1:
            raise ProviderHTTPError(503)
        return envelope

    def parse_snapshot(response):
        observed_at = current[0]
        offer = ProviderMarketOffer(
            provider="licensed-feed",
            external_market_id="market-123",
            event_scope="match-123",
            family="goals_total",
            selection_schema=("over", "under"),
            line="2.5",
            period="regulation",
            settlement_rules="90 minutes only",
            source_authorized=True,
            data_coverage=0.95,
            settlement_reliability=0.995,
            sample_size=1200,
            source_quality=0.95,
            competition_coverage=0.8,
            usefulness=0.9,
            resource_cost=2,
            source_observed_at=observed_at,
        )
        observation = ProviderObservationBatch(
            provider_id="licensed-feed",
            source_endpoint="https://feed.example.test/v1/markets",
            observed_at_utc=observed_at,
            raw_payload=response.raw_body,
            records=(ProviderObservationRecord("market-123", "active"),),
            collector_version="wp55-integration-test",
            response_status=response.status_code,
            response_headers=dict(response.headers),
        )
        return ProviderMarketSnapshot((offer,), observation)

    adapter = HTTPSJSONMarketFeedAdapter(
        provider_id="licensed-feed",
        offers_url="https://feed.example.test/v1/offers",
        parse_offers=lambda _: (),
        snapshot_url="https://feed.example.test/v1/markets",
        parse_snapshot=parse_snapshot,
        json_fetcher=fetch,
    )
    markets = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    polling = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    policy = DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"}))
    authorization = CaptureAuthorization(
        provider_id="licensed-feed",
        approval_reference="approval:wp55-test",
        rights_review_reference="rights:wp55-test",
        valid_from_utc=current[0] - timedelta(minutes=1),
        valid_until_utc=current[0] + timedelta(hours=1),
    )
    common = dict(
        adapters=[adapter],
        registry=markets,
        polling_registry=polling,
        intervals_seconds={"licensed-feed": 60},
        policy=policy,
        observation_ledger=ledger,
        capture_authorizations={"licensed-feed": authorization},
        clock=lambda: current[0],
    )

    failed = run_scheduled_discovery_cycle(now=current[0], **common)
    assert failed.discoveries == ()
    assert failed.polled_providers == ()
    assert failed.failures[0].error_code == "http_503"
    assert ledger.observations_as_of(current[0]) == []
    assert polling.events("licensed-feed")[-1]["event_type"] == "poll_failed"
    assert polling.events("licensed-feed")[-1]["reason_code"] == "http_503"

    # First failure schedules the next attempt after a bounded 2x interval.
    current[0] += timedelta(seconds=121)
    recovered = run_scheduled_discovery_cycle(now=current[0], **common)
    assert recovered.failures == ()
    assert recovered.polled_providers == ("licensed-feed",)
    assert len(recovered.discoveries) == 1
    assert recovered.discoveries[0].eligible

    rows = ledger.observations_as_of(current[0])
    assert len(rows) == 1
    assert rows[0]["raw_payload"] == raw
    assert rows[0]["payload_sha256"] == hashlib.sha256(raw).hexdigest()
    assert rows[0]["response_status"] == 200
    assert rows[0]["source_record_id"] == "market-123"

    events = polling.events("licensed-feed")
    assert [event["event_type"] for event in events] == [
        "poll_failed", "poll_succeeded",
    ]
    assert [event["reason_code"] for event in events] == [
        "http_503", "ok",
    ]
    health = polling.health("licensed-feed")
    assert health["consecutive_failures"] == 0
    assert health["last_error"] is None
    assert fetch_calls == [
        ("https://feed.example.test/v1/markets", 20.0),
        ("https://feed.example.test/v1/markets", 20.0),
    ]
