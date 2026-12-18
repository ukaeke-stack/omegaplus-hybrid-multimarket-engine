from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.markets.polling import ProviderPollingRegistry


NOW = datetime(2026, 12, 18, 6, 0, tzinfo=timezone.utc)
ALLOWED = frozenset({"licensed-feed"})


def test_unallowlisted_provider_cannot_be_registered_or_claimed(tmp_path):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    with pytest.raises(PermissionError):
        registry.register("unknown", 60, authorized_providers=ALLOWED, now=NOW)
    assert not registry.claim_due("unknown", authorized_providers=ALLOWED, now=NOW)


def test_claim_is_durable_and_prevents_overlapping_poll(tmp_path):
    path = tmp_path / "polling.sqlite"
    registry = ProviderPollingRegistry(path, lease_seconds=30)
    registry.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    assert registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=NOW)
    reopened = ProviderPollingRegistry(path, lease_seconds=30)
    assert not reopened.claim_due(
        "licensed-feed", authorized_providers=ALLOWED, now=NOW + timedelta(seconds=5)
    )
    assert reopened.claim_due(
        "licensed-feed", authorized_providers=ALLOWED, now=NOW + timedelta(seconds=31)
    )


def test_poll_success_resets_failures_and_schedules_next_interval(tmp_path):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    registry.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    assert registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=NOW)
    registry.finish("licensed-feed", success=False, now=NOW, error_code="timeout")
    assert registry.health("licensed-feed")["consecutive_failures"] == 1
    success_time = NOW + timedelta(seconds=120)
    assert registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=success_time)
    registry.finish("licensed-feed", success=True, now=success_time)
    health = registry.health("licensed-feed")
    assert health["consecutive_failures"] == 0
    assert health["last_error"] is None
    assert health["last_success_at"] == success_time.isoformat()
    assert health["next_poll_at"] == (success_time + timedelta(seconds=60)).isoformat()


def test_failure_uses_bounded_exponential_backoff(tmp_path):
    registry = ProviderPollingRegistry(
        tmp_path / "polling.sqlite", maximum_backoff_seconds=180
    )
    registry.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    assert registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=NOW)
    registry.finish("licensed-feed", success=False, now=NOW, error_code="network")
    health = registry.health("licensed-feed")
    assert health["consecutive_failures"] == 1
    assert health["next_poll_at"] == (NOW + timedelta(seconds=120)).isoformat()
    second_poll = NOW + timedelta(seconds=120)
    assert registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=second_poll)
    registry.finish("licensed-feed", success=False, now=second_poll, error_code="network")
    assert registry.health("licensed-feed")["next_poll_at"] == (
        second_poll + timedelta(seconds=180)
    ).isoformat()


def test_naive_timestamps_are_rejected(tmp_path):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    with pytest.raises(ValueError, match="timezone-aware"):
        registry.register("licensed-feed", 60, authorized_providers=ALLOWED,
                          now=datetime(2026, 12, 18))


def test_cannot_record_result_without_a_live_lease(tmp_path):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    registry.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    with pytest.raises(RuntimeError, match="lease"):
        registry.finish("licensed-feed", success=True, now=NOW)
