from datetime import datetime, timezone

from omegaplus_engine.markets.discovery import (
    DiscoveryPolicy,
    ProviderMarketOffer,
    canonical_contract,
    discover_markets,
)


def offer(line: str, *, provider: str = "licensed-feed", market_id: str = "m1") -> ProviderMarketOffer:
    return ProviderMarketOffer(
        provider=provider,
        external_market_id=market_id,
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


def test_numeric_offer_lines_are_discovered_without_a_fixed_line_list() -> None:
    policy = DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"}))
    offers = tuple(offer(line, market_id=f"market-{line}") for line in ("20.5", "10.5", "8.5", "4.5", "21.5"))
    discovered = discover_markets(offers, policy=policy)

    assert len(discovered) == 5
    assert {row.offers[0].line for row in discovered} == {"20.5", "10.5", "8.5", "4.5", "21.5"}
    assert all(row.eligible for row in discovered)


def test_equivalent_numeric_line_formatting_maps_to_same_contract() -> None:
    assert canonical_contract(offer("20.50")) == canonical_contract(offer("20.5"))


def test_different_numeric_lines_remain_distinct_contracts() -> None:
    assert canonical_contract(offer("20.5")) != canonical_contract(offer("21.5"))


def test_non_numeric_provider_line_labels_remain_supported() -> None:
    assert canonical_contract(offer("home +1.5")) != canonical_contract(offer("away +1.5"))
