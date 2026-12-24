# Admin provider and collector status read contract

## Scope

APP-34 adds account-scoped, read-only API routes for provider and collector status:

- `GET /v1/admin/providers/status` requires `providers.read`.
- `GET /v1/admin/collectors/status` requires `collectors.read`.

The routes are presentation APIs. They do not configure providers, start or stop
collectors, rotate credentials, or trigger ingestion.

## Source integration

The FastAPI factory accepts optional server-side resolver functions. Each resolver
receives the already-authenticated account selector and returns a bounded list of
status mappings. The resolver must independently enforce the account boundary when
its underlying records are account-owned.

If a resolver is not configured, the route returns HTTP 503
`status_source_not_connected`. Resolver errors return a generic HTTP 503 without
exposing exception text. Malformed or oversized results return HTTP 502. The API
does not manufacture sample provider or collector rows.

## Exposed fields

Provider records may expose only:

- `provider_id`, `name`, `lifecycle`, `decision`, `health`
- `last_success_at_utc`, `last_error_code`

Collector records may expose only:

- `collector_id`, `status`
- `last_started_at_utc`, `last_completed_at_utc`, `next_run_at_utc`
- `records_new`, `records_reused`, `last_error_code`

Credentials, authorization headers, raw provider payloads, private URLs, exception
messages, and arbitrary resolver fields are not returned. The API caps each result
at 500 rows and string values at 500 characters. Timestamp fields suffixed
`_utc` must contain timezone-aware ISO-8601 values with a zero UTC offset;
responses are normalized to a canonical `Z` suffix. When both collector
start and completion timestamps are present, completion cannot precede start.

## Authorization

The route checks the authenticated server-side principal against the selected account.
The account header is a selector, not proof of membership. Existing policy grants
provider reads to data administrators and auditors, and collector reads to operations
administrators, data administrators, and auditors.

## Operational truth

A provider's rights approval is not equivalent to live connectivity or health.
A collector being configured is not proof that it is running. Integrations must
derive health, timestamps and counts from authoritative runtime telemetry and
persistent worker state. Until those sources are injected and verified, the API
returns not connected rather than presenting invented status.

## Release gates

Before wiring production resolvers:

1. Identify the authoritative provider registry and worker scheduler/status store.
2. Ensure account scope is derived from verified membership and enforced by the source.
3. Define freshness and stale-status semantics for health and last-run timestamps.
4. Ensure resolver output contains no secrets or raw provider response bodies.
5. Add contract tests against a non-production deployment and failure scenarios.
6. Keep all write operations behind separate permissions, step-up checks and audit events.
