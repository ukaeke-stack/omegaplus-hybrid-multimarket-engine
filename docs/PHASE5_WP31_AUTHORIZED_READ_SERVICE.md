# Phase 5 WP31 — Authorized Prediction Centre Read Service

Status: framework-neutral domain/application service added in a draft PR.

## Implemented

- `PredictionCentreReadService` exposes two read-only operations: paginated forecast history and verified performance reports.
- Both operations require principal ID, account ID, market ID and candidate ID.
- An injected `ReadAuthorizer` must explicitly return boolean `True`; false, null or other values deny access.
- Authorization occurs before forecast ledger or report service access.
- Performance reports are returned only when the verified-report service marks them `verified_audit_backed`.
- No settlement, forecast mutation or write operation is exposed.
- Tests cover authorized reads, account denial before data access, report verification gating and blank identity rejection.

## Important deployment boundary

This repository currently has no established HTTP framework, session/token middleware or tenant identity provider. This change therefore does **not** claim to create a deployed authenticated HTTP API. An HTTP adapter must:
1. Validate a real session or access token.
2. Obtain principal identity from the validated credential, never from a client-supplied principal field.
3. Resolve account membership/roles through a trusted identity provider.
4. Supply a concrete authorizer implementation backed by that membership data.
5. Map authorization failures to HTTP 401/403 without leaking resource existence.
6. Apply rate limits, audit access and enforce request-size limits.

The current authorizer is an interface boundary, not an implemented identity provider. Until a concrete provider and transport adapter are wired, this service is not a production security boundary.

## Remaining

- Concrete authentication/session provider and account membership store.
- HTTP routes and request/response schemas.
- Tenant-scoped forecast persistence; current forecast ledger query is market/candidate scoped.
- Rate limiting, access audit, API integration tests and CI evidence.
- Production deployment and UI consumption.

