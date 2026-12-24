# Result-poll operations read API

## Endpoint

The authenticated control plane exposes:

`GET /api/v1/admin/result-poll-attempts`

The endpoint requires the explicit `OMEGAPLUS_RESULT_POLL_LEDGER_DB` setting. It opens an existing SQLite database using URI `mode=ro`. It does not create a missing file, run migrations, initialize tables, or write poll records. A missing or incompatible database returns service unavailable.

## Filters and pagination

Supported query parameters:

- `provider_id`
- `provider_fixture_id` (requires `provider_id`)
- `canonical_fixture_id`
- `result_state`: `not_settled`, `completed`, `corrected`, `postponed`, `abandoned`, `unknown`, or `poll_error`
- `collection_kind`: `prospective` or `historical_backfill`
- `limit`: 1–200, default 50
- `offset`: non-negative integer, default 0

Unknown, repeated, blank, or invalid parameters return HTTP 400. Responses are no-store and use the existing security headers and Basic Authentication boundary.

## Returned evidence

The read model exposes poll identity, provider and fixture identifiers, request/response/append-start timestamps, monotonic transport duration, endpoint, HTTP status, payload digest, result state, collection kind, error code and bounded provenance. It deliberately excludes raw response payload bytes. Provenance is returned only when it is a JSON object containing approved keys (`adapter`, `transport`, `discovery_snapshot_id`, `fixture_observation_id`, `observation_fingerprint`) with non-empty string values no longer than 256 characters and a serialized size no greater than 2 KiB. Invalid, unapproved or oversized provenance is omitted and marked `provenance_valid=false`.

When both provider and provider-fixture identifiers are supplied, the response also includes the prospective observation interval between the last observed `not_settled` state before the first observed `completed` state and that first completed response receipt.

## Interpretation limits

- Response receipt is a local observation, not the provider's publication timestamp.
- The first observed completed response is an upper bound on result availability, not proof of the exact moment the result became available.
- Historical backfill rows are visible for audit but are excluded from the prospective availability interval.
- This endpoint does not authorize historical training, establish chronological eligibility, prove provider health, or activate a collector.
- The result-poll ledger schema must already exist. The read endpoint never migrates or repairs it.
