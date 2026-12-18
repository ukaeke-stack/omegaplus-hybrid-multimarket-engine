from omegaplus_engine.markets.discovery import DiscoveryPolicy, ProviderMarketOffer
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
    provider_id = "licensed-feed"

    def fetch_market_offers(self):
        return [make_offer()]


def test_discovery_cycle_persists_and_dispatches_only_eligible_markets(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    dispatched = []
    result = run_discovery_cycle(
        [FakeAuthorizedAdapter()], registry, policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})), training_dispatch=dispatched.append
    )
    assert len(result) == 1 and result[0].eligible
    assert len(dispatched) == 1
    assert registry.list_markets(eligible_only=True)[0]["contract_id"] == result[0].contract_id


def test_discovery_cycle_does_not_dispatch_rejected_market(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")

    class WeakAdapter:
        provider_id = "licensed-feed"

        def fetch_market_offers(self):
            from dataclasses import replace
            return [replace(make_offer(), source_authorized=False)]

    dispatched = []
    result = run_discovery_cycle([WeakAdapter()], registry, policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})), training_dispatch=dispatched.append)
    assert not result[0].eligible
    assert dispatched == []
    assert registry.list_markets(eligible_only=True) == ()


def test_discovery_handoff_is_enqueued_once_across_repeated_cycles(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    calls = []
    adapter = FakeAuthorizedAdapter()
    run_discovery_cycle([adapter], registry, policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})), training_dispatch=calls.append)
    run_discovery_cycle([adapter], registry, policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})), training_dispatch=calls.append)
    assert len(calls) == 1
    assert registry.pending_training() == ()


def test_failed_training_handoff_remains_pending_and_is_retryable(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    adapter = FakeAuthorizedAdapter()

    def fail(_market):
        raise RuntimeError("training service unavailable")

    import pytest
    with pytest.raises(RuntimeError):
        run_discovery_cycle([adapter], registry, policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})), training_dispatch=fail)
    pending = registry.pending_training()
    assert len(pending) == 1
    assert registry.list_markets(eligible_only=True)[0]["contract_id"] == pending[0]
    assert registry.record_training_dispatch_failure(pending[0], "retry requested") is None


def test_failed_handoff_retries_when_contract_reappears(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    adapter = FakeAuthorizedAdapter()
    import pytest
    with pytest.raises(RuntimeError):
        run_discovery_cycle([adapter], registry, policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})), training_dispatch=lambda _m: (_ for _ in ()).throw(RuntimeError()))
    delivered = []
    run_discovery_cycle([adapter], registry, policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})), training_dispatch=delivered.append)
    assert len(delivered) == 1
    assert registry.pending_training() == ()


def test_pending_training_is_not_dispatched_if_current_discovery_rejects_contract(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    import pytest

    # First cycle enqueues an eligible contract but cannot hand it off.
    with pytest.raises(RuntimeError):
        run_discovery_cycle(
            [FakeAuthorizedAdapter()], registry,
            policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
            training_dispatch=lambda _market: (_ for _ in ()).throw(RuntimeError("offline")),
        )
    pending = registry.pending_training()
    assert len(pending) == 1

    class NewlyUnauthorizedAdapter:
        provider_id = "licensed-feed"

        def fetch_market_offers(self):
            from dataclasses import replace
            return [replace(make_offer(), source_authorized=False)]

    dispatched = []
    rejected = run_discovery_cycle(
        [NewlyUnauthorizedAdapter()], registry,
        policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
        training_dispatch=dispatched.append,
    )
    assert len(rejected) == 1 and not rejected[0].eligible
    assert dispatched == []
    assert registry.pending_training() == pending



def test_unallowlisted_provider_is_not_polled(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")

    class UnapprovedAdapter:
        provider_id = "unapproved-feed"

        def fetch_market_offers(self):
            raise AssertionError("unallowlisted provider must not be contacted")

    result = run_discovery_cycle(
        [UnapprovedAdapter()], registry,
        policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
    )
    assert result == ()
    assert registry.list_markets() == ()


def test_adapter_cannot_claim_another_providers_allowlist_entry(tmp_path):
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")

    class MismatchedAdapter:
        provider_id = "licensed-feed"

        def fetch_market_offers(self):
            from dataclasses import replace
            return [replace(make_offer(), provider="different-provider")]

    import pytest
    with pytest.raises(ValueError, match="different provider"):
        run_discovery_cycle(
            [MismatchedAdapter()], registry,
            policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
        )
    assert registry.list_markets() == ()



def test_pending_training_handoff_survives_process_restart_with_stable_idempotency_key(tmp_path):
    database = tmp_path / "markets.sqlite"
    first_process = MarketDiscoveryRegistry(database)
    adapter = FakeAuthorizedAdapter()

    import pytest
    with pytest.raises(RuntimeError):
        run_discovery_cycle(
            [adapter], first_process,
            policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
            training_dispatch=lambda _market: (_ for _ in ()).throw(RuntimeError("worker stopped")),
        )

    pending_before_restart = first_process.pending_training()
    assert len(pending_before_restart) == 1
    stable_contract_id = pending_before_restart[0]

    restarted_process = MarketDiscoveryRegistry(database)
    assert restarted_process.pending_training() == (stable_contract_id,)
    delivered = []
    run_discovery_cycle(
        [adapter], restarted_process,
        policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
        training_dispatch=delivered.append,
    )
    assert len(delivered) == 1
    assert delivered[0].contract_id == stable_contract_id
    assert restarted_process.pending_training() == ()


def test_pending_training_handoff_rehydrates_without_a_new_provider_poll(tmp_path):
    database = tmp_path / "markets.sqlite"
    first_process = MarketDiscoveryRegistry(database)
    import pytest

    with pytest.raises(RuntimeError):
        run_discovery_cycle(
            [FakeAuthorizedAdapter()], first_process,
            policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
            training_dispatch=lambda _market: (_ for _ in ()).throw(RuntimeError("worker stopped")),
        )
    contract_id = first_process.pending_training()[0]

    restarted_process = MarketDiscoveryRegistry(database)
    delivered = []
    result = run_discovery_cycle(
        [], restarted_process,
        policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
        training_dispatch=delivered.append,
    )

    assert result == ()
    assert len(delivered) == 1
    assert delivered[0].contract_id == contract_id
    assert delivered[0].offers[0].settlement_rules == "90 minutes only"
    assert restarted_process.pending_training() == ()


def test_pending_training_snapshot_round_trips_timezone_aware_source_timestamp(tmp_path):
    from dataclasses import replace
    from datetime import datetime, timezone

    observed_at = datetime(2026, 12, 18, 10, 15, tzinfo=timezone.utc)
    offer = replace(make_offer(), source_observed_at=observed_at)
    registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")

    class TimestampAdapter:
        provider_id = "licensed-feed"

        def fetch_market_offers(self):
            return [offer]

    import pytest
    with pytest.raises(RuntimeError):
        run_discovery_cycle(
            [TimestampAdapter()], registry,
            policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
            training_dispatch=lambda _market: (_ for _ in ()).throw(RuntimeError("worker stopped")),
        )

    restored = registry.pending_training_markets()
    assert len(restored) == 1
    assert restored[0].offers[0].source_observed_at == observed_at


def test_corrupt_older_snapshot_does_not_starve_later_pending_market(tmp_path):
    import json
    import sqlite3
    from dataclasses import replace

    registry_path = tmp_path / "markets.sqlite"
    registry = MarketDiscoveryRegistry(registry_path)
    second_offer = replace(make_offer(), external_market_id="corners-total", family="corners_total")

    class TwoMarketAdapter:
        provider_id = "licensed-feed"

        def fetch_market_offers(self):
            return [make_offer(), second_offer]

    import pytest
    with pytest.raises(RuntimeError):
        run_discovery_cycle(
            [TwoMarketAdapter()], registry,
            policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
            training_dispatch=lambda _market: (_ for _ in ()).throw(RuntimeError("worker stopped")),
        )

    pending = registry.pending_training()
    assert len(pending) == 2
    with sqlite3.connect(registry_path) as db:
        db.execute(
            "UPDATE discovered_markets SET offers_json=? WHERE contract_id=?",
            (json.dumps([{"legacy": True}]), pending[0]),
        )
        db.execute(
            "UPDATE training_dispatch_queue SET created_at='2000-01-01 00:00:00' WHERE contract_id=?",
            (pending[0],),
        )

    restored = registry.pending_training_markets(limit=1)
    assert len(restored) == 1
    assert restored[0].contract_id == pending[1]
    assert registry.pending_training() == pending
