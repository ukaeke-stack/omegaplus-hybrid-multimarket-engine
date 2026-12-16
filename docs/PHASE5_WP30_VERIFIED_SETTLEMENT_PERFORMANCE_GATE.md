# Phase 5 WP30 — Verified Settlement-to-Performance Gate

Status: implementation proposal in draft PR; not merged or deployed.

## Purpose

Prevent the Prediction Centre performance report path from treating a generic ledger settlement provenance string as proof of independent result verification.

## Implemented in this branch

- `VerifiedSettlementAuditStore.list_settlement_records()` exposes recorded settlement audit events in append order.
- `VerifiedPerformanceReportService` composes with the existing `ShadowPerformanceReportService` and requires the concrete append-only `VerifiedSettlementAuditStore`.
- Every settled row in a report must match exactly one recorded settlement audit event by settlement fingerprint.
- The recorded event fingerprint is recomputed from its canonical stored payload.
- The corresponding unique `settlement_authorized` event must exist and agree on fixture identity, consensus fingerprint and evidence provenance.
- Market and candidate cohort identity must match the requested report.
- Fixture ID and Over 2.5 outcome are checked against the independently reconciled final score in the audit payload.
- The returned report carries source IDs, independence groups, evidence IDs/hashes, policy version, consensus fingerprint, audit event key and audit fingerprint. The wrapper recomputes the final report fingerprint after adding verification metadata.
- Missing, duplicate, mismatched or unpaired audit evidence fails closed.

## Tests added

Synthetic tests cover a valid paired audit trail, absent audit record, score/outcome mismatch and append-only mutation rejection. These tests are committed but have not been executed in this environment; do not treat them as passing until CI reports a successful run.

## Trust boundaries still outstanding

- This is a domain composition service, not an authenticated HTTP endpoint.
- It does not authenticate users or enforce account/tenant access.
- The SQLite append-only triggers protect against ordinary application-level update/delete operations, not privileged database-file tampering. The audit store explicitly is not WORM storage.
- It assumes the audit events were created by the guarded `VerifiedResultSettlementService`; a production composition root must ensure only that service can write the audit store.
- Real provider adapters, credentials, source ownership/independence review, persistent production database, external immutable retention, monitoring and end-to-end tests remain outstanding.
- It does not deploy or connect the browser Prediction Centre.

## Acceptance criteria for completion

1. Production composition root wires the guarded result verification service, settlement ledger, audit store and report gate as one controlled dependency graph.
2. No other application component can write verified settlement audit events or directly settle production forecasts.
3. Authenticated read-only endpoints enforce tenant authorization and expose only gated reports.
4. Integration tests prove unverified, conflicting, void and ambiguous results cannot contribute to performance metrics.
5. CI passes; production storage, backups and external audit retention are reviewed.
6. The browser Prediction Centre consumes the authenticated API, not a local/session-only source of truth.

WP30 is therefore **partially implemented**. It establishes an audit-backed report gate at the domain layer, but does not establish a complete production trust boundary.
