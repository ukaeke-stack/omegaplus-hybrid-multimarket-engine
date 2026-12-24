# Freshness policy administration API

## Endpoint

`GET /api/v1/admin/freshness-policies`

The endpoint returns persisted source-specific freshness policy definitions for administrative inspection. It requires the same configured HTTP Basic authentication as the other admin APIs.

Configure `OMEGAPLUS_FRESHNESS_POLICIES_DB` with the path to an existing SQLite policy database. The API opens it in read-only mode. Missing configuration, a missing database, an incompatible schema, or a database integrity error returns HTTP 503. A missing database is never created.

## Query parameters

| Parameter | Meaning | Default |
|---|---|---|
| `source` | Exact source identifier | No filter |
| `operation` | Exact operation identifier | No filter |
| `limit` | Page size, integer 1–500 | 100 |
| `offset` | Non-negative integer row offset | 0 |

Unknown parameters, repeated parameters, blank filters, malformed integers, and out-of-range pagination return HTTP 400. The response contains `total`, `limit`, `offset`, and `items`. Items expose policy identity/version, exact scope, threshold, validity window, evidence reference, status, and explicit approval metadata.

## Interpretation and safety

- A policy row is a definition, not a telemetry observation.
- `provisional` is not approval. The API does not approve policies or infer SLOs.
- A threshold is meaningful only with its source, operation, exact scope, validity window, and evidence reference.
- A missing policy means no fallback threshold. The API does not manufacture defaults.
- This endpoint does not establish provider health, ingestion completeness, result availability, chronological training eligibility, prediction readiness, or model-serving authorization.
- The API performs no writes, migrations, provider calls, collector activation, or worker scheduling.
- Responses use `Cache-Control: no-store`.

The backing SQLite store validates its required columns, composite primary key, append-only triggers, and per-row fingerprints. Incompatible schema or altered policy content fails closed.
