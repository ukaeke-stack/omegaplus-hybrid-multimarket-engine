from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.provider_replay_protection import ReplayProtectionStore


NOW = datetime(2026, 12, 17, 20, 0, tzinfo=timezone.utc)


def challenge(**overrides):
    values = {
        "request_id": "request-1", "nonce": "nonce-1",
        "market_id": "over_2_5", "provider_id": "serving-eu-1",
        "issued_at": NOW - timedelta(seconds=1),
        "expires_at": NOW + timedelta(seconds=30), "now": NOW,
    }
    values.update(overrides)
    return values


def test_consumes_challenge_once_and_rejects_exact_replay():
    store = ReplayProtectionStore()
    assert store.consume(**challenge()) is True
    assert store.consume(**challenge()) is False


def test_nonce_reuse_is_rejected_even_with_a_different_request_id():
    store = ReplayProtectionStore()
    assert store.consume(**challenge()) is True
    assert store.consume(**challenge(request_id="request-2")) is False


def test_request_id_reuse_is_rejected_even_with_a_different_nonce():
    store = ReplayProtectionStore()
    assert store.consume(**challenge()) is True
    assert store.consume(**challenge(nonce="nonce-2")) is False


@pytest.mark.parametrize("changes, message", [
    ({"expires_at": NOW}, "expired"),
    ({"issued_at": NOW + timedelta(seconds=10)}, "future"),
    ({"expires_at": NOW + timedelta(minutes=3)}, "lifetime"),
    ({"expires_at": NOW - timedelta(seconds=1)}, "lifetime"),
    ({"market_id": ""}, "market_id"),
    ({"provider_id": ""}, "provider_id"),
])
def test_rejects_invalid_challenge(changes, message):
    with pytest.raises(ValueError, match=message):
        ReplayProtectionStore().consume(**challenge(**changes))


def test_requires_timezone_aware_challenge_timestamps():
    with pytest.raises(ValueError, match="timezone-aware"):
        ReplayProtectionStore().consume(**challenge(issued_at=datetime(2026, 12, 17, 19, 59)))


def test_replay_state_survives_store_restart(tmp_path):
    path = str(tmp_path / "replay.sqlite")
    first = ReplayProtectionStore(path)
    assert first.consume(**challenge()) is True
    first.close()
    second = ReplayProtectionStore(path)
    assert second.consume(**challenge()) is False
    second.close()


def test_distinct_market_and_provider_challenges_are_independent():
    store = ReplayProtectionStore()
    assert store.consume(**challenge()) is True
    assert store.consume(**challenge(
        request_id="request-2", nonce="nonce-2", market_id="draw",
        provider_id="serving-us-1",
    )) is True
