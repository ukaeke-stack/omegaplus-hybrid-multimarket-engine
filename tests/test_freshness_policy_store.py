from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import sqlite3
import pytest

from omegaplus_engine.operations.freshness_policy import FreshnessPolicy
from omegaplus_engine.operations.freshness_policy_store import FreshnessPolicyStore

NOW = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
SCOPE = {"sport_id": "football", "provider_id": "provider-a"}


def policy(**overrides):
    values = {
        "policy_id": "provider-a-fixture-poll",
        "version": 1,
        "source": "provider-a-poller",
        "operation": "fixture_poll",
        "scope": SCOPE,
        "freshness_seconds": 420,
        "valid_from_utc": NOW - timedelta(days=1),
        "evidence_ref": "measurement:cadence-1",
    }
    values.update(overrides)
    return FreshnessPolicy(**values)


def test_policy_store_persists_and_resolves_exact_scope(tmp_path):
    path = tmp_path / "freshness.db"
    store = FreshnessPolicyStore(path)
    assert store.register(policy(), registered_at_utc=NOW) is True
    store.close()

    reopened = FreshnessPolicyStore(path, read_only=True)
    resolved = reopened.resolve(
        source="provider-a-poller",
        operation="fixture_poll",
        scope=SCOPE,
        at_utc=NOW,
    )
    assert resolved.policy_id == "provider-a-fixture-poll"
    assert resolved.freshness_seconds == 420
    assert reopened.list_policies(source="provider-a-poller") == [resolved]
    reopened.close()


def test_identical_registration_is_idempotent(tmp_path):
    store = FreshnessPolicyStore(tmp_path / "freshness.db")
    assert store.register(policy(), registered_at_utc=NOW) is True
    assert store.register(policy(), registered_at_utc=NOW + timedelta(seconds=1)) is False
    assert len(store.list_policies()) == 1
    store.close()


def test_conflicting_reuse_of_policy_identity_and_version_fails(tmp_path):
    store = FreshnessPolicyStore(tmp_path / "freshness.db")
    store.register(policy(), registered_at_utc=NOW)
    with pytest.raises(ValueError, match="conflicting evidence"):
        store.register(policy(freshness_seconds=600), registered_at_utc=NOW)
    store.close()


def test_policy_versions_are_separate_immutable_records(tmp_path):
    store = FreshnessPolicyStore(tmp_path / "freshness.db")
    store.register(policy(), registered_at_utc=NOW)
    store.register(policy(version=2, freshness_seconds=600), registered_at_utc=NOW)
    assert [item.version for item in store.list_policies()] == [1, 2]
    store.close()


def test_read_only_store_rejects_registration_and_does_not_mutate_file(tmp_path):
    path = tmp_path / "freshness.db"
    writable = FreshnessPolicyStore(path)
    writable.register(policy(), registered_at_utc=NOW)
    writable.close()
    before = path.read_bytes()
    readonly = FreshnessPolicyStore(path, read_only=True)
    with pytest.raises(PermissionError, match="read-only"):
        readonly.register(policy(version=2), registered_at_utc=NOW)
    readonly.close()
    assert path.read_bytes() == before


def test_read_only_store_does_not_create_missing_database(tmp_path):
    path = tmp_path / "missing.db"
    with pytest.raises(FileNotFoundError):
        FreshnessPolicyStore(path, read_only=True)
    assert not path.exists()


def test_read_only_store_rejects_memory_database():
    with pytest.raises(ValueError, match="existing file"):
        FreshnessPolicyStore(":memory:", read_only=True)


def test_append_only_triggers_reject_update_and_delete(tmp_path):
    store = FreshnessPolicyStore(tmp_path / "freshness.db")
    store.register(policy(), registered_at_utc=NOW)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute(
            "UPDATE freshness_policies SET version=2 WHERE policy_id=?",
            ("provider-a-fixture-poll",),
        )
    store._db.rollback()
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute(
            "DELETE FROM freshness_policies WHERE policy_id=?",
            ("provider-a-fixture-poll",),
        )
    store._db.rollback()
    store.close()


def test_registration_requires_timezone_aware_timestamp(tmp_path):
    store = FreshnessPolicyStore(tmp_path / "freshness.db")
    with pytest.raises(ValueError, match="timezone-aware"):
        store.register(policy(), registered_at_utc=datetime(2026, 12, 24, 10))
    store.close()


def test_registration_requires_policy_object(tmp_path):
    store = FreshnessPolicyStore(tmp_path / "freshness.db")
    with pytest.raises(TypeError, match="FreshnessPolicy"):
        store.register(object(), registered_at_utc=NOW)
    store.close()


def test_exact_scope_resolution_does_not_fall_back(tmp_path):
    store = FreshnessPolicyStore(tmp_path / "freshness.db")
    store.register(policy(), registered_at_utc=NOW)
    with pytest.raises(LookupError):
        store.resolve(
            source="provider-a-poller",
            operation="fixture_poll",
            scope={"sport_id": "football"},
            at_utc=NOW,
        )
    store.close()


def test_concurrent_identical_registration_is_idempotent(tmp_path):
    store = FreshnessPolicyStore(tmp_path / "freshness.db")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(
            lambda _: store.register(policy(), registered_at_utc=NOW),
            range(8),
        ))
    assert results.count(True) == 1
    assert results.count(False) == 7
    store.close()
