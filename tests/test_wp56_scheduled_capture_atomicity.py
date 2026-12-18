from datetime import datetime, timedelta, timezone
from dataclasses import replace

from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.markets.capture import (
    CaptureAuthorization,
    ProviderMarketSnapshot,
    ProviderObservationBatch,
    ProviderObservationRecord,
)
from omegaplus_engine.markets.discovery import DiscoveryPolicy, ProviderMarketOffer
from omegaplus_engine.markets.polling import ProviderPollingRegistry
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry
from omegaplus_engine.markets.service import run_scheduled_discovery_cycle


def _offer(market_id: str, observed_at: datetime) -> ProviderMarketOffer:
    return ProviderMarketOffer(
        provider="approved-feed",
        external_market_id=market_id,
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
        source_observed_at=observed_at,
    )


def test_scheduled_capture_rolls_back_batch_and_blocks_discovery_on_row_failure(
    tmp_path, monkeypatch
):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    polling = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    discovery = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    authorization = CaptureAuthorization(
        "approved-feed",
        "approval:wp56",
        "rights-review:wp56",
        now - timedelta(minutes=1),
        now + timedelta(hours=1),
    )
    raw = b'{"markets":[{"id":"m-1"},{"id":"m-2"}]}'

    class Adapter:
        provider_id = "approved-feed"

        def fetch_market_snapshot(self, *, timeout_seconds):
            assert timeout_seconds == 20.0
            return ProviderMarketSnapshot(
                (_offer("m-1", now), _offer("m-2", now)),
                ProviderObservationBatch(
                    provider_id="approved-feed",
                    source_endpoint="https://feed.example.test/markets",
                    observed_at_utc=now,
                    raw_payload=raw,
                    records=(
                        ProviderObservationRecord("m-1"),
                        ProviderObservationRecord("m-2"),
                    ),
                    collector_version="wp56-test",
                    response_status=200,
                    response_headers={"content-type": "application/json"},
                ),
            )

    original = ledger.append_observation
    calls = 0

    def fail_second_row(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("simulated second-row database failure")
        return original(**kwargs)

    monkeypatch.setattr(ledger, "append_observation", fail_second_row)
    result = run_scheduled_discovery_cycle(
        [Adapter()],
        discovery,
        polling,
        now=now,
        intervals_seconds={"approved-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=frozenset({"approved-feed"})),
        observation_ledger=ledger,
        capture_authorizations={"approved-feed": authorization},
        clock=lambda: now,
    )

    assert calls == 2
    assert result.discoveries == ()
    assert result.polled_providers == ()
    assert len(result.failures) == 1
    assert result.failures[0].provider_id == "approved-feed"
    assert result.failures[0].error_code == "RuntimeError"
    assert result.failures[0].disposition == "retry"
    assert ledger.observations_as_of(now) == []
