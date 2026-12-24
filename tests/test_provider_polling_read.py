from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.markets.polling import ProviderPollingRegistry
from omegaplus_engine.operations.provider_polling_read import ProviderPollingReadStore

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
ALLOWLIST = frozenset({"provider-a", "provider-b", "provider-c", "provider-d"})


def _seed(path):
    registry = ProviderPollingRegistry(path, lease_seconds=60)
    for provider in ALLOWLIST:
        registry.register(provider, 300, authorized_providers=ALLOWLIST, now=NOW)

    active = registry.claim_due("provider-a", authorized_providers=ALLOWLIST, now=NOW)
    assert active
    expired = registry.claim_due("provider-b", authorized_providers=ALLOWLIST, now=NOW)
    assert expired
    registry.finish(
        "provider-b", lease_token=expired, success=False,
        now=NOW + timedelta(seconds=61), error_code="temporary_error",
    )
    quarantined = registry.claim_due(
        "provider-c", authorized_providers=ALLOWLIST,
        now=NOW + timedelta(seconds=61),
    )
    assert quarantined
    registry.quarantine(
        "provider-c", lease_token=quarantined, reason_code="schema_mismatch",
        actor="operator", now=NOW + timedelta(seconds=62),
    )
    return registry


def test_read_model_reports_lease_and_schedule_states_without_tokens(tmp_path):
    path = tmp_path / "scheduler.sqlite"
    registry = _seed(path)
    registry.close if hasattr(registry, "close") else None
    store = ProviderPollingReadStore(path)
    try:
        result = store.snapshot(as_of_utc=NOW + timedelta(seconds=63))
    finally:
        store.close()
    assert result["total"] == 4
    items = {item["provider_id"]: item for item in result["items"]}
    assert items["provider-a"]["lease_state"] == "lease_active"
    assert items["provider-a"]["schedule_state"] == "in_progress"
    assert items["provider-b"]["lease_state"] == "unleased"
    assert items["provider-c"]["lease_state"] == "quarantined"
    assert items["provider-c"]["schedule_state"] == "blocked"
    assert "lease_token" not in items["provider-a"]
    assert result["interpretation"].endswith("not_worker_process_liveness_or_provider_health")


def test_expired_lease_is_not_called_worker_dead_or_provider_failed(tmp_path):
    path = tmp_path / "scheduler.sqlite"
    registry = ProviderPollingRegistry(path, lease_seconds=30)
    registry.register("provider-a", 300, authorized_providers=frozenset({"provider-a"}), now=NOW)
    token = registry.claim_due("provider-a", authorized_providers=frozenset({"provider-a"}), now=NOW)
    assert token
    store = ProviderPollingReadStore(path)
    try:
        item = store.snapshot(as_of_utc=NOW + timedelta(seconds=31))["items"][0]
    finally:
        store.close()
    assert item["lease_state"] == "lease_expired"
    assert item["schedule_state"] == "due"
    assert item["consecutive_failures"] == 0


def test_snapshot_filters_and_paginates(tmp_path):
    path = tmp_path / "scheduler.sqlite"
    _seed(path)
    store = ProviderPollingReadStore(path)
    try:
        page = store.snapshot(provider_id="provider-b", limit=1)
        assert page["total"] == 1
        assert page["returned"] == 1
        assert page["items"][0]["provider_id"] == "provider-b"
        assert store.snapshot(limit=2, offset=3)["returned"] == 1
    finally:
        store.close()


def test_read_model_does_not_create_missing_database(tmp_path):
    path = tmp_path / "missing.sqlite"
    with pytest.raises(FileNotFoundError):
        ProviderPollingReadStore(path)
    assert not path.exists()


def test_read_model_rejects_in_memory_database():
    with pytest.raises(ValueError, match="file-backed"):
        ProviderPollingReadStore(":memory:")


def test_read_model_rejects_incompatible_schema(tmp_path):
    path = tmp_path / "wrong.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE provider_poll_state (provider_id TEXT)")
    db.commit()
    db.close()
    with pytest.raises(sqlite3.OperationalError, match="schema is incompatible"):
        ProviderPollingReadStore(path)


def test_read_only_snapshot_does_not_mutate_scheduler_database(tmp_path):
    path = tmp_path / "scheduler.sqlite"
    _seed(path)
    before = path.read_bytes()
    store = ProviderPollingReadStore(path)
    try:
        store.snapshot(as_of_utc=NOW)
    finally:
        store.close()
    assert path.read_bytes() == before


@pytest.mark.parametrize("limit", [0, -1, True, 1.5, 201])
def test_snapshot_rejects_invalid_limit(tmp_path, limit):
    path = tmp_path / "scheduler.sqlite"
    _seed(path)
    store = ProviderPollingReadStore(path)
    try:
        with pytest.raises(ValueError, match="limit"):
            store.snapshot(limit=limit)
    finally:
        store.close()


@pytest.mark.parametrize("offset", [-1, True, 1.5])
def test_snapshot_rejects_invalid_offset(tmp_path, offset):
    path = tmp_path / "scheduler.sqlite"
    _seed(path)
    store = ProviderPollingReadStore(path)
    try:
        with pytest.raises(ValueError, match="offset"):
            store.snapshot(offset=offset)
    finally:
        store.close()


def test_snapshot_requires_timezone_aware_evaluation_time(tmp_path):
    path = tmp_path / "scheduler.sqlite"
    _seed(path)
    store = ProviderPollingReadStore(path)
    try:
        with pytest.raises(ValueError, match="timezone-aware"):
            store.snapshot(as_of_utc=datetime(2026, 12, 24, 12))
    finally:
        store.close()
