# Persistent fixture database lifecycle (APP-34)

## Configuration

APP-34 adds a small SQLite lifecycle boundary around the APP-31
`FixtureStore`. It is deliberately not a hosting-provider or database-vendor
decision.

- `OMEGAPLUS_DATABASE_PATH` selects the SQLite file.
- If unset, the local default is `var/omegaplus/fixtures.sqlite3`.
- `OMEGAPLUS_TRUSTED_FIXTURE_SOURCE_IDS` is a comma-separated operator
  allowlist used only for source verification assertions.
- Parent directories are created when the database is opened.
- Empty paths, in-memory SQLite and SQLite URI strings are rejected because
  this lifecycle is intended to be persistent and filesystem-backed.

Example:

```bash
export OMEGAPLUS_DATABASE_PATH=/var/lib/omegaplus/fixtures.sqlite3
export OMEGAPLUS_TRUSTED_FIXTURE_SOURCE_IDS=approved-source-a,approved-source-b
```

The trusted-source allowlist is security-sensitive configuration. Keep it in
deployment configuration, review changes, and do not put secrets or credentials
in source control. Source IDs are not credentials.

## Lifecycle and readiness

Use `FixtureDatabase(settings)` as a context manager or call `open()` and
`close()` explicitly. The wrapper owns one `FixtureStore` connection.
`health()` returns `ready` only when the connection can be queried and the
schema version is supported. Health output includes aggregate counts only; it
does not reveal the configured path or environment values.

The APP-31 schema is stamped as SQLite `user_version=1`. Existing databases
with version zero are treated as the current APP-31 baseline and stamped once.
A database with a version newer than this package supports is rejected; it is
never silently downgraded. Future schema changes must add an explicit,
ordered migration before increasing the supported version.

## Limits and production gates

- This is local SQLite persistence, not a managed or multi-node database.
- WAL mode and the existing store lock do not establish safe multi-process
  write scaling, automated backups, point-in-time recovery or disaster recovery.
- No database URL, credentials, network database driver, hosting provider,
  deployment secret, backup job or migration runner is introduced.
- Production deployment still requires an approved storage topology, backup
  and restore drills, file permissions, monitoring, and operational ownership.
- The lifecycle does not connect a fixture provider or mark source data verified
  unless its source ID is explicitly allowlisted.
- The FastAPI app remains host-assembled; this change does not open a database
  during module import or create a public app instance.

## Example

```python
from omegaplus_engine.data.fixture_database import (
    FixtureDatabase,
    FixtureDatabaseSettings,
)

settings = FixtureDatabaseSettings.from_env()
with FixtureDatabase(settings) as database:
    if database.health()["status"] != "ready":
        raise RuntimeError("fixture database is not ready")
    store = database.store
    # Inject store into the application services here.
```
