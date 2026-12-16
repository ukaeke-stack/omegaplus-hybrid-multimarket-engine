# Phase 5 WP28 — Prediction Centre Read-Only Integration Contract

Status: design and integration audit; not a deployed API.

## Decision

Do not duplicate the existing browser Prediction Centre work. The application shell and forecast-result workflow already exist as separate draft PRs:

- APP shell: PR #269
- Validated result rendering: PR #276
- Result persistence/retrieval boundary: PR #279
- Forecast history UI: PR #280

These branches are stacked on the application-shell branch, not on the Phase 5 settlement/drift branch. They are not merged and must not be assumed to contain Phase 5 settlement or drift capabilities. This document defines the integration seam between those independently developed tracks.

## Current verified capabilities and limits

| Capability | Existing implementation | Current boundary |
|---|---|---|
| Forecast display | APP-20 validated result renderer | Presentation only; no production service |
| Forecast archive | APP-21 repository and APP-22 history UI | Browser prototype adapter; no authenticated server persistence |
| Verified result evidence | Phase 5 evidence store, signature re-verification and source-group consensus | Requires real provider credentials, provider-specific adapters, source ownership review and fixture mappings |
| Shadow settlement | VerifiedResultSettlementService | On-demand only; no provider polling scheduler |
| Performance diagnostics | ShadowPerformanceDriftAnalyzer | Explicit baseline/recent windows; descriptive only; no scheduled monitor |
| User-facing reporting | No production authenticated read-only reporting endpoint identified in this branch | WP28 remains incomplete |

The APP-22 prototype explicitly does not infer match outcomes, settlement or accuracy. Preserve that restriction until a verified settlement record exists.

## Read-only API surface required

The eventual authenticated API should expose separate resources, not a single mutable dashboard snapshot:

1. `GET /v1/forecasts/{publication_id}`
   - Immutable publication identity, publication timestamp, fixture identity, market, model/candidate version, forecast probability distribution, uncertainty, calibration metadata, source provenance and content fingerprint.
   - Return the exact published revision. A correction must be a new linked publication/revision event; never overwrite the earlier record.

2. `GET /v1/forecasts/{publication_id}/settlement`
   - One of `pending`, `settled`, `void`, `postponed`, `abandoned`, or `unverified`.
   - For settled records, include verified final score/outcome, settlement timestamp, source IDs, independent-source group IDs, evidence IDs, evidence hashes, consensus fingerprint, policy version and settlement fingerprint.
   - For non-settled records, include a reason code and no fabricated score or accuracy contribution.

3. `GET /v1/performance/reports/{report_id}`
   - Immutable report ID/fingerprint, candidate and benchmark IDs, market, explicit UTC kickoff windows, forecast count, settled count, coverage, Brier score, log loss, ECE/MCE where supported, confidence intervals, calculation version and generated timestamp.
   - Include sample-size policy and explicit `insufficient_sample` status. Never convert missing metrics to zero.

4. `GET /v1/forecasts` and `GET /v1/performance/reports`
   - Bounded, paginated, filterable listings. Stable cursor pagination and deterministic ordering are required. The shadow forecast ledger now has a bounded keyset-pagination primitive ordered by `(kickoff_utc, match_id)`; this is a storage read primitive, not yet an authenticated HTTP endpoint.
   - Filters must be validated and must not permit cross-account access.

## Data authority and invariants

- Forecast history must read immutable published forecast records, not reconstruct old forecasts from the current model.
- Settlement status must come only from the guarded VerifiedResultSettlementService path and its ledger/audit evidence. Do not accept a client-supplied score, outcome, source list, consensus object or settlement status.
- Performance calculations must consume eligible settled forecasts and verified settlement outcomes. Pending, void, postponed, abandoned, unverified, ambiguous or conflicting records are excluded and counted by reason.
- Preserve forecast-time and result-time provenance separately. Do not substitute retrieval time for event kickoff or provider publication time.
- Keep candidate/market/cohort identity fixed within a report. Do not mix incompatible model versions, benchmark versions or dataset fingerprints.
- Use UTC in API payloads; clients may render local time but must not rewrite stored timestamps.
- Every report must carry a reproducible fingerprint and calculation/policy version.
- A zero-row report is `insufficient_sample`, not 0% accuracy or perfect performance.

## Security and operational requirements before production

- Authenticate every request and enforce account/tenant authorization at the server boundary.
- Apply read-only database credentials and parameterized queries. Reporting endpoints must not invoke settlement, publication, promotion or strategy mutation.
- Do not expose HMAC secrets, raw provider credentials, private response bodies or unrelated user data.
- Rate-limit and bound pagination, date ranges and report computations.
- Audit report access where required by the account's security policy.
- Add schema-versioned response contracts, contract tests, authorization tests, pagination tests, and tests proving that tampered or unverified evidence cannot appear as settled.
- The SQLite append-only triggers are not tamper-proof WORM storage. Production retention requires restricted file permissions, encrypted backups, external immutable retention and audit monitoring.
- No public endpoint, production database, account authentication, live provider, or production deployment is claimed by this work.

## Required integration sequence

1. Reconcile APP-20/21/22 branches with the latest application-shell branch and resolve their stacked PRs without discarding changes.
2. Implement a server-side read-only reporting service over immutable publication, settlement and performance stores.
3. Add authenticated API routes and tenant-scoped authorization; keep writes in separate services.
4. Add contract and integration tests using synthetic records only, including pending/void/conflict/insufficient-sample cases.
5. Connect the browser repository adapter to the authenticated API; remove session-only persistence as the production source of truth.
6. Run end-to-end tests proving that a published forecast can be viewed, later settled only after independent verified evidence, and reflected in a reproducible performance report.
7. Only then mark WP28 complete. Deployment remains a separate approval and operational gate.

## Completion status

WP28 is **in progress, not complete**. The UI prototype work exists in PRs #269/#276/#279/#280, but is not merged and does not yet consume Phase 5 verified settlement or drift records. PR #476 adds stable keyset pagination to the shadow forecast ledger. Its stacked continuation adds `ShadowPerformanceReportService`, a deterministic UTC-windowed report builder with candidate/benchmark Brier score, log loss, ECE/MCE, coverage, settlement provenance and fingerprint. Reports return `insufficient_sample` and null metrics below the configured minimum; an empty window never becomes zero accuracy. This is a domain-layer reporting primitive only: it trusts the ledger supplied to it and does not itself authenticate settlement sources, authenticate users, enforce tenant boundaries, or expose HTTP routes. The ledger must be populated exclusively through the guarded verified-settlement path before any report is described as independently verified. The authenticated API, authorization, production persistence and end-to-end wiring remain outstanding.
