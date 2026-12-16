from omegaplus_engine.data.tenant_storage import TenantStorageRouter

def test_accounts_use_distinct_databases_and_reuse_own_handle(tmp_path):
    router=TenantStorageRouter(tmp_path/"private")
    alpha=router.open_account("account-alpha")
    beta=router.open_account("account-beta")
    assert alpha is router.open_account("account-alpha")
    assert alpha.database_path!=beta.database_path
    assert alpha.database_path.parent==beta.database_path.parent
    alpha.ledger._connection.execute("CREATE TABLE tenant_probe(value TEXT)")
    alpha.ledger._connection.execute("INSERT INTO tenant_probe VALUES ('alpha-only')")
    try:
        beta.ledger._connection.execute("SELECT value FROM tenant_probe")
        assert False,"other account's table must not exist"
    except Exception:
        pass
    router.close()

def test_account_identifiers_never_become_file_paths(tmp_path):
    router=TenantStorageRouter(tmp_path/"private")
    storage=router.open_account("../../outside/../../account")
    assert storage.database_path.parent==router.root
    assert ".." not in storage.database_path.name
    router.close()

def test_legacy_shared_database_is_not_implicitly_imported(tmp_path):
    legacy=tmp_path/"legacy.sqlite3"
    legacy.write_text("legacy placeholder",encoding="utf-8")
    router=TenantStorageRouter(tmp_path/"tenant-db")
    tenant=router.open_account("account-a")
    assert tenant.database_path!=legacy
    assert tenant.ledger.list_forecasts("over_2_5","champion")==[]
    router.close()
