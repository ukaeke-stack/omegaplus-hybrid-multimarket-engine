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
