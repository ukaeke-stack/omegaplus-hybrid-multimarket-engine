# Phase 5 WP33 — Tenant-Isolated Forecast and Performance Persistence Contract

Status: contract and gap assessment; implementation blocked pending a tenant-aware forecast persistence adapter.

## Repository evidence

The WP32 Prediction Centre read service authorizes a principal against an account, then calls:

- `ledger.list_forecasts_page(market_id, candidate_id, limit, cursor)`
- `verified_report_service.build(market_id, candidate_id, ...)`

The account identifier is not passed to either data access call. The existing report service also reads forecasts and settlements by market and candidate only. The verified settlement audit store lists events by event key or globally; its stored event payload is not, by itself, a tenant-scoped query boundary.

Therefore, the current authorization check is a useful application gate but does **not** prove row-level tenant isolation. A shared ledger could return cross-account rows after one account has passed authorization. WP33 must not label this safe or production-ready until storage itself scopes every read.

## Required storage contract

The production forecast repository must expose account-scoped methods. Account identity must come from the authenticated server-side principal/authorization result, never from a client-controlled query parameter.

Minimum contract:

- `list_forecasts_page(account_id, market_id, candidate_id, limit, cursor)`
- `list_settlements(account_id, market_id, candidate_id)`
- `get_forecast(account_id, forecast_id)`
- `list_verified_settlement_audit(account_id, market_id, candidate_id)`

All reads must include `account_id` in the database predicate. Composite keys and indexes must include account identity where appropriate. Cursor tokens must be bound to account, market, candidate, sort order and filter fingerprint; a cursor issued for one account must fail closed when reused by another.

## Data integrity and migration rules

1. Add a non-null tenant/account ownership key to forecast publication records and all account-owned performance projections.
2. Backfill existing rows only from authoritative ownership records. If ownership cannot be established, quarantine the row; do not assign it to a default account.
3. Preserve immutable publication and settlement history. Do not rewrite old forecast payloads or settlement evidence to manufacture tenant ownership.
4. Enforce tenant scope in repository SQL and, where supported, database row-level security. Application authorization remains an additional layer, not a substitute.
5. Keep global model evaluation artifacts separate from account-owned published forecast records. A model candidate ID is not an account boundary.
6. Ensure report fingerprints include the account scope and the exact scoped cohort.
7. Do not expose raw settlement evidence from another account through error messages, counts, pagination metadata, or report provenance.

## Mandatory isolation tests

- Account A cannot list, retrieve, settle, or report on Account B records even when market and candidate IDs match.
- A cursor generated for Account A is rejected for Account B.
- A report cohort contains only records owned by the authorized account.
- Missing or ambiguous ownership is denied/quarantined, not treated as shared.
- Authorization denial occurs before repository access.
- Direct repository calls without an account scope are rejected.
- Verified audit evidence must resolve to the same account and forecast identity as the scoped publication.
- Pagination remains stable under concurrent append-only publication without crossing tenant boundaries.

## Implementation decision

Do not retrofit the current generic ledger by filtering returned global rows in the read service: that would load unauthorized data into application memory and leave other call paths exposed. First identify and adapt the canonical forecast publication/settlement persistence implementation, then wire the read service to the account-scoped repository protocol and run integration tests against the actual database.

## Acceptance gate

WP33 is complete only when the production persistence implementation, migration/backfill policy, account-bound cursors, report/audit scoping, and cross-account integration tests are committed and CI passes. This document alone is not tenant isolation, and this branch does not enable API exposure or production deployment.
