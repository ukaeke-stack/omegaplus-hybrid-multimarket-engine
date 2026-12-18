from dataclasses import replace
import pytest

from omegaplus_engine.markets.discovery import DiscoveryPolicy
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry
from omegaplus_engine.markets.service import run_discovery_cycle
from omegaplus_engine.markets.training_handoff import (
    SQLiteTrainingInbox,
    TrainingHandoffConflict,
    training_job_idempotency_key,
)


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


def _policy():
    return DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"}))


def test_training_inbox_acceptance_is_durable_and_idempotent(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    inbox_path = tmp_path / "training-inbox.sqlite"
    run_discovery_cycle([_Adapter()], registry, policy=_policy())
    market = registry.pending_training_markets()[0]

    first = SQLiteTrainingInbox(inbox_path)
    assert first.accept(market) is True

    restarted = SQLiteTrainingInbox(inbox_path)
    assert restarted.accept(market) is False
    jobs = restarted.list_jobs()
    assert len(jobs) == 1
    assert jobs[0]["contract_id"] == market.contract_id
    assert jobs[0]["idempotency_key"] == training_job_idempotency_key(market.contract_id)


def test_accept_then_producer_crash_replay_does_not_duplicate_job(tmp_path):
    registry_path = tmp_path / "markets.sqlite"
    inbox_path = tmp_path / "training-inbox.sqlite"
    first_registry = MarketDiscoveryRegistry(registry_path)
    inbox = SQLiteTrainingInbox(inbox_path)

    class AcceptThenCrash:
        def __call__(self, market):
            assert inbox.accept(market) is True
            raise RuntimeError("simulated producer crash after downstream acceptance")

    with pytest.raises(RuntimeError):
        run_discovery_cycle(
            [_Adapter()], first_registry, policy=_policy(),
            training_dispatch=AcceptThenCrash(),
        )
    contract_id = first_registry.pending_training()[0]

    restarted_registry = MarketDiscoveryRegistry(registry_path)
    restarted_inbox = SQLiteTrainingInbox(inbox_path)
    replayed = []
    run_discovery_cycle(
        [], restarted_registry, policy=_policy(),
        training_dispatch=lambda market: replayed.append(restarted_inbox.accept(market)),
    )

    assert len(replayed) == 1
    assert replayed == [False]
    assert len(restarted_inbox.list_jobs()) == 1
    assert restarted_inbox.list_jobs()[0]["contract_id"] == contract_id
    assert restarted_registry.pending_training() == ()


def test_same_contract_with_changed_payload_is_rejected(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    run_discovery_cycle([_Adapter()], registry, policy=_policy())
    market = registry.pending_training_markets()[0]
    inbox = SQLiteTrainingInbox(tmp_path / "training-inbox.sqlite")
    assert inbox.accept(market) is True

    changed = replace(market, score=market.score + 0.01)
    with pytest.raises(TrainingHandoffConflict):
        inbox.accept(changed)
    assert len(inbox.list_jobs()) == 1


def test_same_key_cannot_be_rebound_to_another_contract(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    run_discovery_cycle([_Adapter()], registry, policy=_policy())
    market = registry.pending_training_markets()[0]
    inbox = SQLiteTrainingInbox(tmp_path / "training-inbox.sqlite")
    key = training_job_idempotency_key(market.contract_id)
    assert inbox.accept(market, idempotency_key=key) is True

    other = replace(market, contract_id="different-contract")
    with pytest.raises(TrainingHandoffConflict):
        inbox.accept(other, idempotency_key=key)
