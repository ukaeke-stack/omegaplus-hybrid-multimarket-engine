from omegaplus_engine.markets.discovery import (
    DiscoveryPolicy,
    ProviderMarketOffer,
    discover_markets,
)


def offer(**changes):
    values = dict(
        provider="book-a", external_market_id="m-1", event_scope="football_match",
        family="total_goals", selection_schema=("over", "under"), line="2.5",
        period="regulation_90_plus_stoppage",
        settlement_rules="90 minutes plus stoppage; extra time excluded",
        source_authorized=True, data_coverage=.9, settlement_reliability=.995,
        sample_size=1200, source_quality=.95, competition_coverage=.8,
        usefulness=.9, resource_cost=10,
    )
    values.update(changes)
    return ProviderMarketOffer(**values)


def test_equivalent_provider_offers_are_deduplicated():
    policy = DiscoveryPolicy(authorized_providers=frozenset({"book-a", "book-b"}))
    rows = discover_markets([offer(), offer(provider="book-b", external_market_id="other")], policy=policy)
    assert len(rows) == 1
    assert len(rows[0].offers) == 2
    assert rows[0].eligible


def test_distinct_settlement_contracts_remain_separate():
    policy = DiscoveryPolicy(authorized_providers=frozenset({"book-a", "book-b"}))
    rows = discover_markets([
        offer(),
        offer(provider="book-b", settlement_rules="90 minutes plus extra time"),
    ], policy=policy)
    assert len(rows) == 2


def test_unauthorized_or_weak_market_is_retained_but_rejected():
    policy = DiscoveryPolicy(authorized_providers=frozenset({"book-a"}))
    rows = discover_markets([offer(source_authorized=False, data_coverage=.2)], policy=policy)
    assert not rows[0].eligible
    assert "provider_not_in_admin_allowlist" in rows[0].rejection_reasons
    assert "insufficient_data_coverage" in rows[0].rejection_reasons


def test_policy_thresholds_are_configurable():
    rows = discover_markets([offer()], policy=DiscoveryPolicy(minimum_sample_size=2000, authorized_providers=frozenset({"book-a"})))
    assert not rows[0].eligible
    assert "insufficient_sample_size" in rows[0].rejection_reasons


def test_untrusted_duplicate_offer_cannot_poison_authorized_contract():
    from dataclasses import replace
    trusted = offer()
    untrusted = replace(
        trusted, provider="unapproved-feed", external_market_id="other-id",
        source_authorized=False, data_coverage=0.0, settlement_reliability=0.0,
        sample_size=0, source_quality=0.0, competition_coverage=0.0,
    )
    policy = DiscoveryPolicy(authorized_providers=frozenset({"book-a"}))
    result = discover_markets([trusted, untrusted], policy=policy)
    assert len(result) == 1
    assert result[0].eligible
    assert {offer.provider for offer in result[0].offers} == {"book-a", "unapproved-feed"}


def test_untrusted_only_offer_never_becomes_eligible():
    from dataclasses import replace
    untrusted = offer(source_authorized=False)
    result = discover_markets([untrusted], policy=DiscoveryPolicy(authorized_providers=frozenset({"book-a"})))
    assert len(result) == 1
    assert not result[0].eligible
    assert "provider_not_in_admin_allowlist" in result[0].rejection_reasons
