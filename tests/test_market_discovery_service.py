from omegaplus_engine.markets.discovery import ProviderMarketOffer
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry
from omegaplus_engine.markets.service import run_discovery_cycle


def make_offer():
    return ProviderMarketOffer(
        provider="licensed-feed", external_market_id="total-2.5",
        event_scope="match", family="goals_total", selection_schema=("over", "under"),
        line="2.5", period="regulation", settlement_rules="90 minutes only",
        source_authorized=True, data_coverage=.9, settlement_reliability=.99,
        sample_size=900, source_quality=.9, competition_coverage=.7,
        usefulness=.8, resource_cost=5,
    )


class FakeAuthorizedAdapter:
    def fetch_market_offers(self):
        return [make_offer()]


def test_discovery_cycle_persists_and_dispatches_only_eligible_markets(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    dispatched = []
    result = run_discovery_cycle(
        [FakeAuthorizedAdapter()], registry, training_dispatch=dispatched.append
    )
    assert len(result) == 1 and result[0].eligible
    assert len(dispatched) == 1
    assert registry.list_markets(eligible_only=True)[0]["contract_id"] == result[0].contract_id


def test_discovery_cycle_does_not_dispatch_rejected_market(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")

    class WeakAdapter:
        def fetch_market_offers(self):
            from dataclasses import replace
            return [replace(make_offer(), source_authorized=False)]

    dispatched = []
    result = run_discovery_cycle([WeakAdapter()], registry, training_dispatch=dispatched.append)
    assert not result[0].eligible
    assert dispatched == []
    assert registry.list_markets(eligible_only=True) == ()
