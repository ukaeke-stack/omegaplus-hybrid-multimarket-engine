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
    registry.enqueue_training(
        tuple(market.contract_id for market in discoveries if market.eligible)
    )
    if training_dispatch is not None:
        by_id = {market.contract_id: market for market in discoveries}
        # Retry pending contracts only when the current authorized feed confirms
        # the same eligible contract is still present.
        for contract_id in registry.pending_training():
            # A queued item is not a standing authorization. The current cycle
            # must rediscover the exact contract and still find it eligible.
            # Missing or newly rejected contracts remain pending for a later
            # independently authorized rediscovery; they are never dispatched.
            market = by_id.get(contract_id)
            if market is None or not market.eligible:
                continue
            try:
                # The receiver must be idempotent on contract_id: delivery is
                # at-least-once if a process fails after enqueue but before ack.
                training_dispatch(market)
            except Exception as exc:
                registry.record_training_dispatch_failure(contract_id, type(exc).__name__)
                raise
            else:
                registry.mark_training_dispatched(contract_id)
    return discoveries
