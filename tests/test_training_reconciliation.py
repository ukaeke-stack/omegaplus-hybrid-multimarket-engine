from dataclasses import replace

from omegaplus_engine.markets.discovery import DiscoveryPolicy
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry
from omegaplus_engine.markets.service import run_discovery_cycle
from omegaplus_engine.markets.training_handoff import SQLiteTrainingInbox
from omegaplus_engine.markets.training_reconciliation import reconcile_training_handoffs


def _offer():
    from omegaplus_engine.markets.discovery import ProviderMarketOffer
    return ProviderMarketOffer(
        provider="licensed-feed", external_market_id="total-2.5",
        event_scope="match", family="goals_total",
        selection_schema=("over", "under"), line="2.5",
        period="regulation", settlement_rules="90 minutes only",
        source_authorized=True, data_coverage=.9, settlement_reliability=.99,
        sample_size=900, source_quality=.9, competition_coverage=.7,
        usefulness=.8, resource_cost=5,
    )


class _Adapter:
    provider_id = "licensed-feed"

    def fetch_market_offers(self):
        return [_offer()]


def _seed_registry(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    run_discovery_cycle(
        [_Adapter()], registry,
        policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
    )
    return registry


def test_reconciliation_accepts_and_acknowledges_pending_contract(tmp_path):
    registry = _seed_registry(tmp_path)
    inbox = SQLiteTrainingInbox(tmp_path / "inbox.sqlite")
    result = reconcile_training_handoffs(registry, inbox)
    assert (result.examined, result.newly_accepted, result.already_accepted,
            result.producer_acknowledged, result.failed) == (1, 1, 0, 1, 0)
    assert len(inbox.list_jobs()) == 1
    assert registry.pending_training() == ()


def test_reconciliation_recovers_crash_after_inbox_acceptance(tmp_path):
    registry = _seed_registry(tmp_path)
    inbox = SQLiteTrainingInbox(tmp_path / "inbox.sqlite")
    market = registry.pending_training_markets()[0]
    assert inbox.accept(market) is True  # crash before producer acknowledgement
    restarted_registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    restarted_inbox = SQLiteTrainingInbox(tmp_path / "inbox.sqlite")
    result = reconcile_training_handoffs(restarted_registry, restarted_inbox)
    assert result.newly_accepted == 0
    assert result.already_accepted == 1
    assert result.producer_acknowledged == 1
    assert result.failed == 0
    assert len(restarted_inbox.list_jobs()) == 1
    assert restarted_registry.pending_training() == ()


def test_conflicting_inbox_payload_is_not_acknowledged(tmp_path):
    registry = _seed_registry(tmp_path)
    inbox = SQLiteTrainingInbox(tmp_path / "inbox.sqlite")
    market = registry.pending_training_markets()[0]
    inbox.accept(replace(market, score=market.score + 0.01))
    result = reconcile_training_handoffs(registry, inbox)
    assert result.failed == 1
    assert result.producer_acknowledged == 0
    assert registry.pending_training() == (market.contract_id,)
    assert registry.list_markets()[0]["contract_id"] == market.contract_id


def test_reconciliation_rejects_invalid_limits(tmp_path):
    registry = _seed_registry(tmp_path)
    inbox = SQLiteTrainingInbox(tmp_path / "inbox.sqlite")
    import pytest
    with pytest.raises(ValueError):
        reconcile_training_handoffs(registry, inbox, limit=0)
