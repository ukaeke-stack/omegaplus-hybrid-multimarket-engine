import pytest
from omegaplus_engine.data.tenant_storage import TenantStorageRouter


def test_accounts_use_distinct_databases_and_reuse_own_handle(tmp_path):
    router = TenantStorageRouter(tmp_path / "private")
    alpha = router.open_account("account-alpha")
    beta = router.open_account("account-beta")
    assert alpha is router.open_account("account-alpha")
    assert alpha.database_path != beta.database_path
    assert alpha.database_path.parent == beta.database_path.parent
    alpha.ledger._connection.execute("CREATE TABLE tenant_probe(value TEXT)")
    alpha.ledger._connection.execute("INSERT INTO tenant_probe VALUES ('alpha-only')")
    with pytest.raises(Exception):
        beta.ledger._connection.execute("SELECT value FROM tenant_probe")
    router.close()


def test_account_identifiers_never_become_file_paths(tmp_path):
    router = TenantStorageRouter(tmp_path / "private")
    storage = router.open_account("../../outside/../../account")
    assert storage.database_path.parent == router.root
    assert ".." not in storage.database_path.name
    router.close()


def test_unowned_existing_database_is_not_adopted(tmp_path):
    root = tmp_path / "private"
    root.mkdir()
    router = TenantStorageRouter(root)
    path = router.database_path_for("account-a")
    path.write_bytes(b"pre-existing unowned database file")
    with pytest.raises(PermissionError, match="no ownership metadata"):
        router.open_account("account-a")
    assert router._accounts == {}
    router.close()


def test_database_copied_under_another_account_path_is_rejected(tmp_path):
    root = tmp_path / "private"
    router = TenantStorageRouter(root)
    original = router.open_account("account-a")
    original_path = original.database_path
    router.close()

    copied_path = router.database_path_for("account-b")
    original_path.replace(copied_path)
    second_router = TenantStorageRouter(root)
    with pytest.raises(PermissionError, match="ownership metadata"):
        second_router.open_account("account-b")
    assert second_router._accounts == {}
    second_router.close()


def test_legacy_shared_database_is_not_implicitly_imported(tmp_path):
    legacy = tmp_path / "legacy.sqlite3"
    legacy.write_text("legacy placeholder", encoding="utf-8")
    router = TenantStorageRouter(tmp_path / "tenant-db")
    tenant = router.open_account("account-a")
    assert tenant.database_path != legacy
    assert tenant.ledger.list_forecasts("over_2_5", "champion") == []
    router.close()
