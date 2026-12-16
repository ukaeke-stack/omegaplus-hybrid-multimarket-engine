# WP43.4 — publication-boundary integration analysis

## Result

The repository does not currently contain a production forecast-serving adapter to wire into. The existing champion runtime is explicitly shadow-only: it returns `status=shadow_forecast_not_production`, `production_eligible=false`, and `deployment_authorized=false`. The paired shadow path likewise marks deployment unauthorized. The architecture document lists an authenticated API and serving layer as a later product boundary, not an implemented service.

This work therefore does not claim production integration. It closes a concrete testable gap at the safety wrapper: a caller could previously supply a valid SERVING context alongside a shadow/research forecast envelope and the wrapper would pass that payload to its publisher callback.

## Implemented guard

`publish_forecast_if_eligible` now rejects forecast envelopes that explicitly identify themselves as non-production through any of these fields:

- `production_eligible: false`
- `deployment_authorized: false`
- `promotion_eligible: false`
- A status string containing `shadow`, `not_production`, or `not_validated`

The stable denial code is `FORECAST_MARKED_NON_PRODUCTION`. The publisher callback is not invoked when this marker is present, even if every context-level serving check passes.

## Regression coverage added

- Shadow champion envelope is blocked under an otherwise-valid serving context.
- Paired shadow and research-not-validated statuses are blocked.
- Each explicit false authorization/eligibility flag is blocked.
- A neutral forecast envelope can still reach the supplied publisher after all context checks pass.
- Denial tests assert the publisher receives no calls.

## Remaining production integration blockers

1. Implement and identify the authenticated serving API and its trusted publication adapter.
2. Derive `PublicationContext` from authoritative fixture, source freshness, artifact registry, approval, monitoring, and dependency records; do not accept caller-asserted booleans as authority.
3. Bind the authenticated principal and authorization decision to the publication request.
4. Persist an immutable publication receipt and audit event with idempotency protection.
5. Add integration tests against the actual serving adapter, including rollback, replay, duplicate submission, authorization failure, and audit-store outage.
6. Run the complete automated test suite and required CI checks before promotion.

## Safety boundary

The new regression tests use callback recorders only. No production API, database, credentials, deployment, betting execution, or user data was accessed or changed. This is a publication-wrapper hardening increment, not authorization to serve forecasts.
