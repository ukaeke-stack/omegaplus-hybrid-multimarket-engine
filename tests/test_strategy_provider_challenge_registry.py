from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.provider_challenge_registry import SQLiteProviderChallengeRegistry


NOW = datetime(2026, 12, 17, 20, 0, tzinfo=timezone.utc)


def test_issues_independent_request_scoped_challenges_for_same_market():
    registry = SQLiteProviderChallengeRegistry()
    first = registry.issue(market_id="over_2_5", provider_id="provider-a", now=NOW)
    second = registry.issue(market_id="over_2_5", provider_id="provider-a", now=NOW)
    assert first.request_id != second.request_id
    assert first.nonce != second.nonce
    assert registry.lookup(market_id="over_2_5", request_id=first.request_id,
                           provider_id="provider-a", now=NOW) == (first.request_id, first.nonce)
    assert registry.lookup(market_id="over_2_5", request_id=second.request_id,
                           provider_id="provider-a", now=NOW) == (second.request_id, second.nonce)


def test_lookup_rejects_market_and_provider_mismatch():
    registry = SQLiteProviderChallengeRegistry()
    item = registry.issue(market_id="over_2_5", provider_id="provider-a", now=NOW)
    with pytest.raises(ValueError, match="context mismatch"):
        registry.lookup(market_id="draw", request_id=item.request_id,
                        provider_id="provider-a", now=NOW)
    with pytest.raises(ValueError, match="context mismatch"):
        registry.lookup(market_id="over_2_5", request_id=item.request_id,
                        provider_id="provider-b", now=NOW)


def test_expired_challenge_is_rejected():
    registry = SQLiteProviderChallengeRegistry()
    item = registry.issue(market_id="draw", provider_id="provider-a", now=NOW,
                          lifetime=timedelta(seconds=5))
    with pytest.raises(ValueError, match="expired"):
        registry.lookup(market_id="draw", request_id=item.request_id,
                        provider_id="provider-a", now=NOW + timedelta(seconds=5))


def test_challenge_lookup_survives_registry_restart(tmp_path):
    path = str(tmp_path / "challenges.sqlite")
    first = SQLiteProviderChallengeRegistry(path)
    item = first.issue(market_id="draw", provider_id="provider-a", now=NOW)
    first.close()
    second = SQLiteProviderChallengeRegistry(path)
    assert second.lookup(market_id="draw", request_id=item.request_id,
                         provider_id="provider-a", now=NOW) == (item.request_id, item.nonce)
    second.close()


def test_rejects_invalid_lifetime_and_missing_identity():
    registry = SQLiteProviderChallengeRegistry()
    with pytest.raises(ValueError, match="market_id"):
        registry.issue(market_id="", provider_id="provider-a", now=NOW)
    with pytest.raises(ValueError, match="lifetime"):
        registry.issue(market_id="draw", provider_id="provider-a", now=NOW,
                       lifetime=timedelta(minutes=3))


def test_atomic_consumption_is_exact_and_one_time():
    registry = SQLiteProviderChallengeRegistry()
    item = registry.issue(market_id="draw", provider_id="provider-a", now=NOW)
    args = {
        "request_id": item.request_id, "nonce": item.nonce,
        "market_id": item.market_id, "provider_id": item.provider_id,
        "issued_at": item.issued_at, "expires_at": item.expires_at,
        "now": NOW + timedelta(seconds=1),
    }
    assert registry.consume(**{**args, "nonce": "wrong"}) is False
    assert registry.consume(**args) is True
    assert registry.consume(**args) is False
    with pytest.raises(ValueError, match="already been consumed"):
        registry.resolve(market_id="draw", request_id=item.request_id,
                         provider_id="provider-a", now=NOW + timedelta(seconds=2))


def test_atomic_consumption_survives_registry_restart(tmp_path):
    path = str(tmp_path / "challenges.sqlite")
    first = SQLiteProviderChallengeRegistry(path)
    item = first.issue(market_id="draw", provider_id="provider-a", now=NOW)
    assert first.consume(
        request_id=item.request_id, nonce=item.nonce, market_id=item.market_id,
        provider_id=item.provider_id, issued_at=item.issued_at,
        expires_at=item.expires_at, now=NOW + timedelta(seconds=1),
    ) is True
    first.close()
    second = SQLiteProviderChallengeRegistry(path)
    with pytest.raises(ValueError, match="already been consumed"):
        second.resolve(market_id="draw", request_id=item.request_id,
                       provider_id="provider-a", now=NOW + timedelta(seconds=2))
    second.close()



def test_atomic_consumption_has_one_winner_across_independent_connections(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = str(tmp_path / "shared-challenges.sqlite")
    issuer = SQLiteProviderChallengeRegistry(path)
    item = issuer.issue(market_id="draw", provider_id="provider-a", now=NOW)
    args = {
        "request_id": item.request_id, "nonce": item.nonce,
        "market_id": item.market_id, "provider_id": item.provider_id,
        "issued_at": item.issued_at, "expires_at": item.expires_at,
        "now": NOW + timedelta(seconds=1),
    }
    barrier = Barrier(2)

    def consume():
        # Each connection is created and used within its owning worker thread.
        registry = SQLiteProviderChallengeRegistry(path)
        try:
            barrier.wait(timeout=5)
            return registry.consume(**args)
        finally:
            registry.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: consume(), range(2)))
        assert sorted(results) == [False, True]
        with pytest.raises(ValueError, match="already been consumed"):
            issuer.resolve(
                market_id="draw", request_id=item.request_id,
                provider_id="provider-a", now=NOW + timedelta(seconds=2),
            )
    finally:
        issuer.close()


def _consume_challenge_in_process(database, args, barrier, results):
    registry = SQLiteProviderChallengeRegistry(database)
    try:
        barrier.wait(timeout=10)
        results.put(registry.consume(**args))
    finally:
        registry.close()


def test_atomic_consumption_has_one_winner_across_processes(tmp_path):
    import multiprocessing

    context = multiprocessing.get_context("spawn")
    path = str(tmp_path / "process-shared-challenges.sqlite")
    issuer = SQLiteProviderChallengeRegistry(path)
    item = issuer.issue(market_id="draw", provider_id="provider-a", now=NOW)
    args = {
        "request_id": item.request_id, "nonce": item.nonce,
        "market_id": item.market_id, "provider_id": item.provider_id,
        "issued_at": item.issued_at, "expires_at": item.expires_at,
        "now": NOW + timedelta(seconds=1),
    }
    barrier = context.Barrier(2)
    results = context.Queue()
    workers = [
        context.Process(
            target=_consume_challenge_in_process,
            args=(path, args, barrier, results),
        )
        for _ in range(2)
    ]
    try:
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=20)
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=5)
        assert [worker.exitcode for worker in workers] == [0, 0]
        outcomes = [results.get(timeout=5), results.get(timeout=5)]
        assert sorted(outcomes) == [False, True]
        with pytest.raises(ValueError, match="already been consumed"):
            issuer.resolve(
                market_id="draw", request_id=item.request_id,
                provider_id="provider-a", now=NOW + timedelta(seconds=2),
            )
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=5)
        results.close()
        issuer.close()
