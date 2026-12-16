# Operational health and readiness (APP-35)

The Match Centre HTTP adapter exposes two dependency-light operational endpoints.

- `GET /health/live` returns `{"status":"alive"}` when the process can serve HTTP. It does not check downstream services.
- `GET /health/ready` returns `{"status":"ready"}` only when the host injects an open `FixtureDatabase` and its health probe succeeds.
- Readiness returns HTTP 503 when no database is injected, the database is closed, the schema is unsupported, or the database health probe fails.

## Host integration

The host remains responsible for constructing and opening `FixtureDatabase`, building `MatchCentreReadService` with the exact `FixtureStore` returned by `database.open()`, injecting the database into `create_match_centre_app(..., database=database)`, and closing it during application shutdown. When the database is open, the app factory rejects a service backed by a different store so readiness cannot report success for storage the Match Centre does not actually use. The factory does not open storage during import or silently create a database connection.

The readiness response deliberately excludes filesystem paths, environment variables, credentials, observation counts, and internal exception text. The liveness endpoint does not depend on database health so orchestration can distinguish a running process from a process that is not ready to receive traffic.

## Scope and limitations

- These endpoints are operational probes, not a complete monitoring system.
- No identity provider, login/session implementation, deployment configuration, metrics exporter, alerting, backup system, or database migration runner is introduced.
- Existing Match Centre authentication and permission checks are unchanged.
- The host must still configure lifecycle startup/shutdown and production storage operations.
