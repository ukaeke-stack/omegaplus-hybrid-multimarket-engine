# Phase 5 — WP31 Authenticated Read-Only Performance API Contract

## Status and scope

This document defines the contract for the authenticated, read-only performance API. It is an implementation contract, not evidence that an API is deployed or operational.

The API joins three existing Phase 5 concerns:
- immutable published forecast records;
- independently verified result evidence and settlement state;
- reproducible performance reports with pagination and filters.

It must not generate forecasts, modify published selections, settle matches from unverified scores, or promote a model.

## Security invariants

1. Every request requires a valid authenticated principal.
2. The account/tenant identifier is derived from the authenticated principal and authorization context. A caller-supplied tenant identifier is never authoritative.
3. Every database read is tenant-scoped before pagination, aggregation, or serialization.
4. Missing, unauthorized, and cross-tenant object identifiers return the same non-enumerating response policy.
5. The API exposes no write, update, delete, settlement, or model-promotion operation.
6. Published forecast content is immutable. Corrections are represented by append-only superseding records and retain the original publication.
7. A result is eligible for settled performance only when its evidence passes the verified-settlement gate. Pending, disputed, rejected, and corrected evidence must remain distinguishable.
8. Secrets, provider credentials, internal evidence payloads, and other tenants' identifiers are never serialized.

## Read endpoints

### `GET /api/v1/performance/forecasts`

Returns the authenticated account's published forecasts.

Supported query parameters:
- `from`, `to`: inclusive UTC publication-time bounds; reject malformed or timezone-naive values.
- `competition`: exact normalized competition identifier.
- `market`: registered market identifier; currently only research-enabled Over 2.5 may be exposed as a selectable forecast market.
- `status`: `pending`, `settled`, `void`, or `disputed`; status is derived from settlement evidence, never client input.
- `cursor`: opaque server-generated continuation token.
- `limit`: bounded positive integer with a conservative server maximum.

Ordering is stable and deterministic: publication timestamp descending, then immutable forecast ID descending. The cursor must bind the normalized filters, tenant scope, sort version, and last-seen ordering tuple. Reject cursors whose scope or filters do not match the request.

### `GET /api/v1/performance/forecasts/{forecast_id}`

Returns one published forecast and its current settlement projection only if it belongs to the authenticated account. Preserve publication-time fields and expose correction/supersession relationships without rewriting history.

### `GET /api/v1/performance/reports`

Returns reproducible report summaries for the authenticated account. Each report identifies:
- report ID and generation timestamp;
- UTC evaluation window and normalized filters;
- eligible, settled, pending, void, disputed, and excluded sample counts;
- coverage and source/provenance summary;
- metric version and calculation version;
- immutable input snapshot/fingerprint.

### `GET /api/v1/performance/reports/{report_id}`

Returns the report detail and its exact evaluation scope. A report must not silently change when new results arrive; generate a new report version or report ID for a changed input snapshot.

## Response and metric rules

- Clearly separate published forecasts from settled outcomes.
- Do not count pending, disputed, rejected, or void selections as wins or losses.
- Report denominators and exclusions beside every rate.
- Include sample size and uncertainty; suppress or mark metrics below the configured minimum sample threshold.
- Keep Brier score, log loss, calibration, and coverage tied to the exact eligible sample and metric version.
- Do not present accuracy as proof of profitability. Closing-line value is omitted when no independently sourced, timestamped closing price exists.
- Use UTC in storage and API timestamps. Localized clients may render Nigeria time (Africa/Lagos) without changing stored values.

## Failure behaviour

- `401`: missing or invalid authentication.
- `403`: authenticated principal lacks the required account capability.
- `404`: object absent or not visible within the caller's tenant.
- `422`: invalid filters, timestamps, cursor, or limit.
- `429`: rate limit exceeded.
- `503`: required publication or verified-evidence dependency unavailable.

Fail closed if tenant context cannot be established, a report snapshot is incomplete, evidence verification is unavailable, or pagination consistency cannot be guaranteed.

## Required tests before implementation can be accepted

1. Unauthenticated requests are rejected on every endpoint.
2. Cross-tenant forecast and report IDs are non-enumerable.
3. Tenant filtering occurs before count, aggregation, ordering, and pagination.
4. Cursor replay under a different account or filter set is rejected.
5. Stable ordering prevents duplicate or skipped records across pages when the underlying append-only ledger grows.
6. Published forecast fields cannot be changed through any API route.
7. Unverified, disputed, rejected, and void results never enter win/loss denominators.
8. Corrected evidence preserves the prior evidence and produces a traceable new report snapshot.
9. Report values are deterministic for the same immutable input snapshot and metric version.
10. Rate limits, malformed input, unavailable dependencies, and authorization failures are covered.
11. API contract and security tests run in CI alongside the full repository suite.

## Acceptance gate

WP31 is complete only when the contract is implemented against the existing authorized read service and persistent stores, the complete test suite and CI pass, tenant-isolation tests provide explicit evidence, and the API is verified in a non-production environment. This document alone does not satisfy those gates.

No production deployment, forecast activation, model promotion, or PR merge is authorized by this work item.
