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

def test_requested_maintenance_drains_active_worker_and_records_exact_ack(tmp_path):
    polling = registry(tmp_path)
    instance = "results-worker-instance-1"
    cycle = "cycle-token-1"
    assert polling.begin_worker_cycle(
        worker_kind="results-backfill",
        worker_instance_id=instance,
        cycle_token=cycle,
        now=NOW,
    )

    maintenance = polling.request_maintenance(owner="migration-708", now=NOW)
    assert polling.claim_due(
        PROVIDER, authorized_providers=ALLOWLIST, now=NOW
    ) is None
    assert not polling.begin_worker_cycle(
        worker_kind="statistics-backfill",
        worker_instance_id="statistics-worker-instance-1",
        cycle_token="cycle-token-2",
        now=NOW,
    )

    readiness = polling.maintenance_readiness(
        maintenance_token=maintenance, now=NOW
    )
    assert readiness["ready"] is False
    assert readiness["active_worker_cycles"] == [{
        "worker_instance_id": instance,
        "worker_kind": "results-backfill",
        "started_at": NOW.isoformat(),
    }]
    assert readiness["acknowledgements"] == []

    polling.end_worker_cycle(
        worker_instance_id=instance, cycle_token=cycle,
        now=NOW + timedelta(seconds=1),
    )
    readiness = polling.maintenance_readiness(
        maintenance_token=maintenance, now=NOW + timedelta(seconds=1)
    )
    assert readiness["ready"] is True
    assert readiness["active_worker_cycles"] == []
    assert readiness["acknowledgements"] == [{
        "worker_instance_id": instance,
        "worker_kind": "results-backfill",
        "acknowledged_at": (NOW + timedelta(seconds=1)).isoformat(),
    }]


def test_worker_cycle_stale_token_cannot_acknowledge_maintenance(tmp_path):
    polling = registry(tmp_path)
    assert polling.begin_worker_cycle(
        worker_kind="statistics-backfill",
        worker_instance_id="statistics-worker-instance-1",
        cycle_token="current-cycle",
        now=NOW,
    )
    maintenance = polling.request_maintenance(owner="migration-708", now=NOW)

    with pytest.raises(RuntimeError, match="stale"):
        polling.end_worker_cycle(
            worker_instance_id="statistics-worker-instance-1",
            cycle_token="stale-cycle",
            now=NOW + timedelta(seconds=1),
        )

    assert polling.maintenance_readiness(
        maintenance_token=maintenance, now=NOW + timedelta(seconds=1)
    )["ready"] is False


def test_unresponsive_worker_cycle_keeps_maintenance_not_ready(tmp_path):
    polling = registry(tmp_path)
    assert polling.begin_worker_cycle(
        worker_kind="results-backfill",
        worker_instance_id="unresponsive-worker",
        cycle_token="cycle-token",
        now=NOW,
    )
    maintenance = polling.request_maintenance(owner="migration-708", now=NOW)

    # No timeout or lease expiry silently removes an unresponsive worker.
    readiness = polling.maintenance_readiness(
        maintenance_token=maintenance, now=NOW + timedelta(hours=2)
    )
    assert readiness["ready"] is False
    assert readiness["active_worker_cycles"][0]["worker_instance_id"] == "unresponsive-worker"

def test_legacy_maintenance_acquisition_refuses_active_worker_cycle(tmp_path):
    polling = registry(tmp_path)
    assert polling.begin_worker_cycle(
        worker_kind="results-backfill",
        worker_instance_id="active-results-worker",
        cycle_token="active-cycle",
        now=NOW,
    )

    with pytest.raises(RuntimeError, match="active leases or cycles"):
        polling.acquire_maintenance(owner="migration-708", now=NOW)

    assert polling.maintenance_status() is None
