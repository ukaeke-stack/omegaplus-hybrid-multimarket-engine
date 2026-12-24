from datetime import datetime, timedelta, timezone
import sqlite3
import pytest

from omegaplus_engine.operations.freshness_policy import FreshnessPolicy
from omegaplus_engine.operations.freshness_policy_store import FreshnessPolicyStore

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
SCOPE = {"sport_id": "football", "provider_id": "provider-a"}


def make_policy(**changes):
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
    values.update(changes)
    return FreshnessPolicy(**values)


def test_register_and_resolve_policy(tmp_path):
    path = tmp_path / "policies.sqlite"
    store = FreshnessPolicyStore(path)
    policy = make_policy()
    assert store.register(policy) is True
    resolved = store.resolve(
        source=policy.source, operation=policy.operation,
        scope=SCOPE, at_utc=NOW,
    )
    assert resolved == policy
    store.close()


def test_exact_replay_is_idempotent_across_restart(tmp_path):
    path = tmp_path / "policies.sqlite"
    policy = make_policy()
    first = FreshnessPolicyStore(path)
    assert first.register(policy) is True
    first.close()
    second = FreshnessPolicyStore(path)
    assert second.register(policy) is False
    assert second.resolve(
        source=policy.source, operation=policy.operation,
        scope=SCOPE, at_utc=NOW,
    ) == policy
    second.close()


def test_conflicting_policy_identity_and_version_fails_closed(tmp_path):
    store = FreshnessPolicyStore(tmp_path / "policies.sqlite")
    store.register(make_policy())
    with pytest.raises(ValueError, match="conflicting content"):
        store.register(make_policy(freshness_seconds=300))
    store.close()


def test_policy_versions_are_append_only(tmp_path):
    store = FreshnessPolicyStore(tmp_path / "policies.sqlite")
    store.register(make_policy())
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        store._db.execute("UPDATE freshness_policies SET freshness_seconds=300")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        store._db.execute("DELETE FROM freshness_policies")
    store.close()


def test_list_filters_and_pagination(tmp_path):
    store = FreshnessPolicyStore(tmp_path / "policies.sqlite")
    store.register(make_policy())
    store.register(make_policy(policy_id="provider-a-results", operation="result_poll"))
    page = store.list_policies(source="provider-a-poller", limit=1, offset=0)
    assert page["total"] == 2
    assert len(page["items"]) == 1
    assert page["items"][0]["policy_id"] == "provider-a-fixture-poll"
    assert store.list_policies(operation="result_poll")["total"] == 1
    store.close()


def test_overlapping_active_policies_are_ambiguous(tmp_path):
    store = FreshnessPolicyStore(tmp_path / "policies.sqlite")
    store.register(make_policy())
    store.register(make_policy(
        policy_id="second-policy", freshness_seconds=600,
    ))
    with pytest.raises(LookupError, match="ambiguous"):
        store.resolve(
            source="provider-a-poller", operation="fixture_poll",
            scope=SCOPE, at_utc=NOW,
        )
    store.close()


def test_no_implicit_cross_scope_fallback(tmp_path):
    store = FreshnessPolicyStore(tmp_path / "policies.sqlite")
    store.register(make_policy())
    with pytest.raises(LookupError, match="no active"):
        store.resolve(
            source="provider-a-poller", operation="fixture_poll",
            scope={"sport_id": "football"}, at_utc=NOW,
        )
    store.close()


def test_read_only_store_does_not_create_missing_database(tmp_path):
    missing = tmp_path / "missing.sqlite"
    with pytest.raises(FileNotFoundError):
        FreshnessPolicyStore(missing, read_only=True)
    assert not missing.exists()


def test_read_only_store_rejects_writes_and_preserves_db(tmp_path):
    path = tmp_path / "policies.sqlite"
    writer = FreshnessPolicyStore(path)
    writer.register(make_policy())
    writer.close()
    before = path.read_bytes()
    reader = FreshnessPolicyStore(path, read_only=True)
    assert reader.list_policies()["total"] == 1
    with pytest.raises(PermissionError, match="read-only"):
        reader.register(make_policy(version=2))
    reader.close()
    assert path.read_bytes() == before


def test_read_only_requires_file_database():
    with pytest.raises(ValueError, match="file-backed"):
        FreshnessPolicyStore(":memory:", read_only=True)


@pytest.mark.parametrize("limit", [0, -1, True, 1.5, 501])
def test_list_rejects_invalid_limit(tmp_path, limit):
    store = FreshnessPolicyStore(tmp_path / "policies.sqlite")
    with pytest.raises(ValueError, match="limit"):
        store.list_policies(limit=limit)
    store.close()


@pytest.mark.parametrize("offset", [-1, True, 1.5])
def test_list_rejects_invalid_offset(tmp_path, offset):
    store = FreshnessPolicyStore(tmp_path / "policies.sqlite")
    with pytest.raises(ValueError, match="offset"):
        store.list_policies(offset=offset)
    store.close()


def test_store_rejects_non_policy(tmp_path):
    store = FreshnessPolicyStore(tmp_path / "policies.sqlite")
    with pytest.raises(TypeError, match="FreshnessPolicy"):
        store.register(object())
    store.close()


def test_resolve_is_not_truncated_by_policy_listing_page_size(tmp_path):
    store = FreshnessPolicyStore(tmp_path / "many-policies.sqlite")
    for index in range(501):
        store.register(make_policy(
            policy_id=f"unrelated-{index:03d}",
            scope={"sport_id": "football", "provider_id": f"other-{index:03d}"},
        ))
    target = make_policy(
        policy_id="zzzz-target-policy",
        scope=SCOPE,
    )
    store.register(target)
    assert store.list_policies(source=target.source, operation=target.operation)["total"] == 502
    assert store.resolve(
        source=target.source,
        operation=target.operation,
        scope=SCOPE,
        at_utc=NOW,
    ) == target
    store.close()


def test_concurrent_duplicate_registration_is_idempotent(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    path = tmp_path / "concurrent-policies.sqlite"
    writers = [FreshnessPolicyStore(path), FreshnessPolicyStore(path)]
    policy = make_policy()
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda store: store.register(policy), writers))
        assert sorted(results) == [False, True]
    finally:
        for writer in writers:
            writer.close()


def test_read_only_store_rejects_incompatible_existing_schema_without_mutation(tmp_path):
    path = tmp_path / "legacy-policies.sqlite"
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE freshness_policies (policy_id TEXT PRIMARY KEY, version INTEGER)"
    )
    connection.commit()
    connection.close()
    before = path.read_bytes()

    with pytest.raises(sqlite3.OperationalError, match="schema is incompatible"):
        FreshnessPolicyStore(path, read_only=True)

    assert path.read_bytes() == before


def test_policy_content_tampering_is_detected_by_fingerprint_on_read(tmp_path):
    path = tmp_path / "tampered-policies.sqlite"
    writer = FreshnessPolicyStore(path)
    policy = make_policy()
    writer.register(policy)
    writer.close()

    connection = sqlite3.connect(path)
    connection.execute("DROP TRIGGER freshness_policies_no_update")
    connection.execute(
        "UPDATE freshness_policies SET freshness_seconds=999 WHERE policy_id=? AND version=?",
        (policy.policy_id, policy.version),
    )
    connection.execute("""
        CREATE TRIGGER freshness_policies_no_update
        BEFORE UPDATE ON freshness_policies
        BEGIN SELECT RAISE(ABORT, 'freshness policy versions are immutable'); END
    """)
    connection.commit()
    connection.close()

    reader = FreshnessPolicyStore(path, read_only=True)
    try:
        with pytest.raises(sqlite3.IntegrityError, match="fingerprint"):
            reader.list_policies()
        with pytest.raises(sqlite3.IntegrityError, match="fingerprint"):
            reader.resolve(
                source=policy.source,
                operation=policy.operation,
                scope=SCOPE,
                at_utc=NOW,
            )
    finally:
        reader.close()


@pytest.mark.parametrize("source", [None, "", "  ", 1])
def test_resolve_rejects_invalid_source_before_database_query(tmp_path, source):
    store = FreshnessPolicyStore(tmp_path / "invalid-input.sqlite")
    with pytest.raises(ValueError, match="source"):
        store.resolve(
            source=source, operation="fixture_poll", scope=SCOPE, at_utc=NOW
        )
    store.close()


@pytest.mark.parametrize("operation", [None, "", "  ", []])
def test_resolve_rejects_invalid_operation_before_database_query(tmp_path, operation):
    store = FreshnessPolicyStore(tmp_path / "invalid-input.sqlite")
    with pytest.raises(ValueError, match="operation"):
        store.resolve(
            source="provider-a-poller", operation=operation, scope=SCOPE, at_utc=NOW
        )
    store.close()


@pytest.mark.parametrize(
    "scope",
    [{}, {"provider_id": ""}, {"provider_id": None}, {1: "provider-a"}],
)
def test_store_resolve_rejects_malformed_scope_before_database_query(tmp_path, scope):
    store = FreshnessPolicyStore(tmp_path / "invalid-scope.sqlite")
    with pytest.raises(ValueError, match="scope"):
        store.resolve(
            source="provider-a-poller", operation="fixture_poll",
            scope=scope, at_utc=NOW,
        )
    store.close()


@pytest.mark.parametrize(
    "at_utc, error",
    [(None, TypeError), (datetime(2026, 12, 24, 12), ValueError)],
)
def test_store_resolve_requires_timezone_aware_datetime(tmp_path, at_utc, error):
    store = FreshnessPolicyStore(tmp_path / "invalid-time.sqlite")
    with pytest.raises(error):
        store.resolve(
            source="provider-a-poller", operation="fixture_poll",
            scope=SCOPE, at_utc=at_utc,
        )
    store.close()


def test_read_only_store_rejects_missing_append_only_trigger(tmp_path):
    path = tmp_path / "missing-trigger.sqlite"
    writer = FreshnessPolicyStore(path)
    writer.register(make_policy())
    writer.close()

    connection = sqlite3.connect(path)
    connection.execute("DROP TRIGGER freshness_policies_no_delete")
    connection.commit()
    connection.close()
    before = path.read_bytes()

    with pytest.raises(sqlite3.OperationalError, match="missing append-only triggers"):
        FreshnessPolicyStore(path, read_only=True)

    assert path.read_bytes() == before


def test_read_only_store_rejects_wrong_primary_key_even_with_all_columns(tmp_path):
    path = tmp_path / "wrong-primary-key.sqlite"
    connection = sqlite3.connect(path)
    connection.execute("""
        CREATE TABLE freshness_policies (
            policy_id TEXT PRIMARY KEY,
            version INTEGER NOT NULL,
            source TEXT NOT NULL,
            operation TEXT NOT NULL,
            scope_json TEXT NOT NULL,
            freshness_seconds INTEGER NOT NULL,
            valid_from_utc TEXT NOT NULL,
            valid_until_utc TEXT,
            evidence_ref TEXT NOT NULL,
            policy_status TEXT NOT NULL,
            approved_by TEXT,
            approval_ref TEXT,
            policy_fingerprint TEXT NOT NULL
        )
    """)
    connection.commit()
    connection.close()

    with pytest.raises(sqlite3.OperationalError, match="invalid composite primary key"):
        FreshnessPolicyStore(path, read_only=True)
