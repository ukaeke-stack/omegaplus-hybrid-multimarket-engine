from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from omegaplus_engine.markets.discovery import DiscoveryPolicy
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry
from omegaplus_engine.markets.service import run_discovery_cycle
from omegaplus_engine.markets.training_handoff import SQLiteTrainingInbox


class _Adapter:
    provider_id = "licensed-feed"

    def fetch_market_offers(self):
        from omegaplus_engine.markets.discovery import ProviderMarketOffer
        return [ProviderMarketOffer(
            provider="licensed-feed", external_market_id="total-2.5",
            event_scope="match", family="goals_total",
            selection_schema=("over", "under"), line="2.5",
            period="regulation", settlement_rules="90 minutes only",
            source_authorized=True, data_coverage=.9,
            settlement_reliability=.99, sample_size=900,
            source_quality=.9, competition_coverage=.7,
            usefulness=.8, resource_cost=5,
        )]


def test_concurrent_acceptance_creates_exactly_one_durable_job(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    run_discovery_cycle(
        [_Adapter()], registry,
        policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
    )
    market = registry.pending_training_markets()[0]
    inbox = SQLiteTrainingInbox(tmp_path / "training-inbox.sqlite")
    barrier = Barrier(2)

    def accept():
        barrier.wait()
        return inbox.accept(market)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _index: accept(), range(2)))

    assert sorted(results) == [False, True]
    assert len(inbox.list_jobs()) == 1
