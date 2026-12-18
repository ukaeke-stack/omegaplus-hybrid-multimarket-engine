"""Scheduled market-discovery cycle with an injected training handoff."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Protocol

from .discovery import (
    DiscoveryPolicy,
    DiscoveredMarket,
    ProviderMarketOffer,
    discover_markets,
)
from .registry import MarketDiscoveryRegistry


class MarketFeedAdapter(Protocol):
    """Adapter contract for an explicitly allowlisted provider feed."""

    provider_id: str

    def fetch_market_offers(self) -> Iterable[ProviderMarketOffer]: ...


def run_discovery_cycle(
    adapters: Iterable[MarketFeedAdapter],
    registry: MarketDiscoveryRegistry,
    *,
    policy: DiscoveryPolicy = DiscoveryPolicy(),
    training_dispatch: Callable[[DiscoveredMarket], None] | None = None,
) -> tuple[DiscoveredMarket, ...]:
    """Poll allowlisted adapters, persist ranked contracts, dispatch eligible ones.

    Provider identity is declared by the adapter and checked against the admin
    allowlist before any network/feed call. Each returned offer must retain that
    same identity; an adapter cannot claim another provider's authorization.
    Dispatch remains at-least-once and must be idempotent on contract_id.
    """
    offers: list[ProviderMarketOffer] = []
    for adapter in adapters:
        provider_id = getattr(adapter, "provider_id", None)
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise ValueError("market adapter must declare a non-empty provider_id")
        if provider_id not in policy.authorized_providers:
            # Do not contact providers that are not explicitly allowlisted.
            continue
        provider_offers = tuple(adapter.fetch_market_offers())
        if any(offer.provider != provider_id for offer in provider_offers):
            raise ValueError("market adapter returned an offer for a different provider")
        offers.extend(provider_offers)

    discoveries = discover_markets(offers, policy=policy)
    registry.record(discoveries)
    registry.enqueue_training(
        tuple(market.contract_id for market in discoveries if market.eligible)
    )
    if training_dispatch is not None:
        by_id = {market.contract_id: market for market in discoveries}
        # A queued item is not a standing authorization. The current cycle
        # must rediscover the exact contract and still find it eligible.
        for contract_id in registry.pending_training():
            market = by_id.get(contract_id)
            if market is None or not market.eligible:
                continue
            try:
                training_dispatch(market)
            except Exception as exc:
                registry.record_training_dispatch_failure(
                    contract_id, type(exc).__name__
                )
                raise
            else:
                registry.mark_training_dispatched(contract_id)
    return discoveries
