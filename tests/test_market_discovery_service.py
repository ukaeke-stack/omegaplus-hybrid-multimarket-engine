from datetime import datetime, timezone

from omegaplus_engine.markets.discovery import DiscoveryPolicy, ProviderMarketOffer
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry
from omegaplus_engine.markets.service import run_discovery_cycle


def make_offer(line: str, *, provider: str = "licensed-feed", external_id: str | None = None) -> ProviderMarketOffer:
    return ProviderMarketOffer(
        provider=provider,
        external_market_id=external_id or f"shots-{line}",
        event_scope="full_match",
        family="total_shots",
        selection_schema=("over", "under"),
        line=line,
        period="full_time",
        settlement_rules="provider-defined regulation time shots",
        source_authorized=True,
        data_coverage=0.9,
        settlement_reliability=0.995,
        sample_size=900,
        source_quality=0.95,
        competition_coverage=0.8,
        usefulness=0.9,
        resource_cost=1.0,
        source_observed_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
    )


class Feed:
    provider_id = "licensed-feed"

    def fetch_market_offers(self):
        return (make_offer("20.5"), make_offer("21.5"))


class UnapprovedFeed:
    provider_id = "unreviewed-feed"

    def fetch_market_offers(self):
        raise AssertionError("unapproved provider must not be polled")


def test_provider_offer_lines_flow_through_existing_discovery_service(tmp_path) -> None:
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    dispatched = []
    policy = DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"}))

    discoveries = run_discovery_cycle(
        (Feed(), UnapprovedFeed()),
        registry,
        policy=policy,
        training_dispatch=dispatched.append,
    )

    assert len(discoveries) == 2
    assert {item.offers[0].line for item in discoveries} == {"20.5", "21.5"}
    assert all(item.eligible for item in discoveries)
    assert len(registry.list_markets()) == 2
    assert len(registry.pending_training()) == 0
    assert {item.contract_id for item in dispatched} == {item.contract_id for item in discoveries}


def test_unapproved_provider_offers_cannot_enter_discovery_or_dispatch(tmp_path) -> None:
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    dispatched = []

    discoveries = run_discovery_cycle(
        (UnapprovedFeed(),),
        registry,
        policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
        training_dispatch=dispatched.append,
    )

    assert discoveries == ()
    assert registry.list_markets() == ()
    assert dispatched == []
