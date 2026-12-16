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

The shadow forecast runtime adapters now require this registry and reject unknown, blocked, pending, rejected, or suspended markets before executing a strategy. This is shadow-runtime gating, not a production-serving integration. Champion promotion still has its separate evidence and authorization controls; binding the eligibility registry into champion promotion remains outstanding. This change does not deploy anything or authorize betting.
