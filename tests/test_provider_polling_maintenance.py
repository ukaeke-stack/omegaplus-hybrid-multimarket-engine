from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.markets.polling import ProviderPollingRegistry


NOW = datetime(2026, 12, 19, 15, tzinfo=timezone.utc)
PROVIDER = "api-football-results-backfill"
ALLOWLIST = frozenset({PROVIDER})


def registry(tmp_path):
    return ProviderPollingRegistry(tmp_path / "scheduler.sqlite", lease_seconds=60)


def test_maintenance_cannot_be_acquired_while_provider_lease_is_active(tmp_path):
    polling = registry(tmp_path)
    polling.register(PROVIDER, 1, authorized_providers=ALLOWLIST, now=NOW)
    worker_token = polling.claim_due(
        PROVIDER, authorized_providers=ALLOWLIST, now=NOW
    )
    assert worker_token

    with pytest.raises(RuntimeError, match="active leases"):
        polling.acquire_maintenance(owner="migration-708", now=NOW)

    assert polling.maintenance_status() is None
    assert polling.owns_active_lease(
        PROVIDER, lease_token=worker_token, now=NOW
    )


def test_maintenance_blocks_new_provider_claims_until_exact_owner_releases(tmp_path):
    polling = registry(tmp_path)
    polling.register(PROVIDER, 1, authorized_providers=ALLOWLIST, now=NOW)

    maintenance_token = polling.acquire_maintenance(
        owner="migration-708", now=NOW
    )
    assert polling.maintenance_status() == {
        "owner": "migration-708",
        "requested_at": NOW.isoformat(),
    }
    assert polling.claim_due(
        PROVIDER, authorized_providers=ALLOWLIST,
        now=NOW + timedelta(seconds=1),
    ) is None

    with pytest.raises(RuntimeError, match="stale"):
        polling.release_maintenance(
            maintenance_token="not-the-owner",
            now=NOW + timedelta(seconds=1),
        )

    assert polling.maintenance_status() is not None
    polling.release_maintenance(
        maintenance_token=maintenance_token,
        now=NOW + timedelta(seconds=2),
    )
    assert polling.maintenance_status() is None

    next_token = polling.claim_due(
        PROVIDER, authorized_providers=ALLOWLIST,
        now=NOW + timedelta(seconds=3),
    )
    assert next_token


def test_expired_provider_lease_does_not_prevent_maintenance(tmp_path):
    polling = registry(tmp_path)
    polling.register(PROVIDER, 1, authorized_providers=ALLOWLIST, now=NOW)
    token = polling.claim_due(
        PROVIDER, authorized_providers=ALLOWLIST, now=NOW
    )
    assert token

    maintenance_token = polling.acquire_maintenance(
        owner="migration-708",
        now=NOW + timedelta(seconds=61),
    )
    assert maintenance_token
    assert polling.claim_due(
        PROVIDER, authorized_providers=ALLOWLIST,
        now=NOW + timedelta(seconds=62),
    ) is None
