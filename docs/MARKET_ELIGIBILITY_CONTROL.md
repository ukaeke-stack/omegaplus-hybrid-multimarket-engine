# Per-market eligibility control

The `MarketEligibilityRegistry` records the current eligibility state independently for every market and preserves an append-only event history.

## States

- `benchmark_blocked`: required benchmark/readiness evidence is missing, skipped, failed, stale, or unavailable.
- `validation_pending`: research and independent validation are incomplete.
- `awaiting_human_approval`: evidence is assembled and awaits accountable human review.
- `approved`: a named human actor recorded approval against a SHA-256 evidence-package fingerprint.
- `rejected` and `suspended`: the market is not eligible.

A market with no state record returns `benchmark_blocked` and `eligible=false`. A skipped benchmark is never translated into a pass. Approval must carry the same evidence fingerprint that was submitted for human review. A later suspension/rejection revokes an earlier approval without deleting history.

## Boundaries

This is a control-plane ledger, not an evidence verifier. A fingerprint binds the approval record to a specific evidence package but does not establish that the package is authentic or sufficient. The trusted review process must independently validate provenance, chronology, holdout separation, calibration, settlement, and market-specific criteria before a human records approval. CI or benchmark actors cannot approve markets.

The shadow forecast runtime adapters require this registry and reject unknown, blocked, pending, rejected, or suspended markets. They check eligibility before computation and again before returning a result; paired shadow forecasts also recheck under a short writer reservation immediately before appending to the shadow ledger. Champion promotion also requires the registry, checks the candidate market identity against the independently assessed market, and requires the approval fingerprint to match the exact promotion-assessment fingerprint. This is control-plane gating, not production-serving authorization or deployment. It does not authorize betting.

## Durable safety operation outbox

`SafetyOperationOutbox` stores suspension/rejection requests in the same SQLite database and connection as the eligibility event ledger. Enqueueing is idempotent; requests remain pending until a worker claims and completes them. Leases, bounded retries, dead-letter status, and append-only audit events provide crash recovery and operator inspection. Applying the eligibility state and marking the operation committed share one SQLite transaction. The outbox does not start a worker process; an operator-managed worker must poll and process requests. It does not authorize production serving or wagering.

## Independent incident fallback

`SafetyIncidentJournal` is a separate durable SQLite journal for recording a safety-state change that could not be confirmed because the primary eligibility/outbox store was unavailable or its operation exhausted retries. It must be configured with a different database file from the eligibility registry. It records the requested state as `state_change_unconfirmed`; it never changes eligibility and never claims that a suspension or rejection succeeded.

Incident IDs are deterministic from the complete failure record, making exact retries idempotent. The journal preserves append-only opening and operator-resolution events, exposes unresolved incidents through `list_unresolved()`, and supports inspection with `get_incident()`. An operator resolution is an audit acknowledgement, not proof that the requested safety state was applied. The operator must separately verify or reapply the eligibility change before resolving the incident. If the independent journal itself cannot persist the record, the caller must surface that persistence failure through an external operational alert; no in-process component can guarantee durable recording when all configured storage is unavailable.

The incident journal is a fallback audit path, not an autonomous worker queue. It does not replace the primary outbox's lease/retry/commit workflow and does not authorize production serving or betting.
