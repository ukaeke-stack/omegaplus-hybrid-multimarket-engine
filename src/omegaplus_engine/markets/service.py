"""Scheduled market-discovery cycle with an injected training handoff."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Protocol
from .discovery import DiscoveryPolicy, DiscoveredMarket, ProviderMarketOffer, discover_markets
from .registry import MarketDiscoveryRegistry


class MarketFeedAdapter(Protocol):
    """Adapter contract for an authorized provider market feed."""
    def fetch_market_offers(self) -> Iterable[ProviderMarketOffer]: ...


def run_discovery_cycle(
    adapters: Iterable[MarketFeedAdapter],
    registry: MarketDiscoveryRegistry,
    *,
    policy: DiscoveryPolicy = DiscoveryPolicy(),
    training_dispatch: Callable[[DiscoveredMarket], None] | None = None,
) -> tuple[DiscoveredMarket, ...]:
    """Poll configured adapters, persist ranked contracts, dispatch eligible ones.

    Adapters are deployment-supplied and must enforce provider permissions. A
    dispatcher is called only for eligible contracts; it must be idempotent and
    independently enforce data-readiness/model release gates.
    """
    offers: list[ProviderMarketOffer] = []
    for adapter in adapters:
        offers.extend(adapter.fetch_market_offers())
    discoveries = discover_markets(offers, policy=policy)
    registry.record(discoveries)
    if training_dispatch is not None:
        for market in discoveries:
            if market.eligible:
                training_dispatch(market)
    return discoveries
