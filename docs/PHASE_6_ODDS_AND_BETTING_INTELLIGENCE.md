# Phase 6 — Odds and Betting Intelligence

**Status:** In progress — Work Plans 29–34  
**Branch:** `phase6/odds-intelligence-foundation`  
**Safety status:** Research and simulation only. Live betting execution remains disabled.

## Work plan sequence

29. Odds acquisition: source/terms registry, immutable quote observations, timestamps, bookmaker/market/selection identity, raw-payload fingerprints and freshness/coverage reporting.
30. Value analysis: remove bookmaker margin correctly, compare eligible market prices with independently validated model probabilities, quantify expected value and uncertainty; do not publish value claims from unapproved models or stale quotes.
31. Risk management: exposure/stake limits, correlated-selection controls, drawdown limits, bankroll assumptions and fail-closed policy tests. Simulation only until separately authorized.
32. Execution preparation: bookmaker adapter contracts, account/balance/price rechecks, idempotency keys, order lifecycle and paper-execution simulator.
33. Authorized execution: remain disabled by default; require explicit operator authorization, supported/legal integration, security review, independent safety tests and per-account controls before any live capability can be enabled.
34. Bet reconciliation: reconcile requested, accepted, rejected, partially accepted, settled, void and corrected orders against independently verified outcomes; preserve immutable audit history.

## Implemented foundation

- `omegaplus_engine.odds.OddsQuote` is an immutable, provenance-bound pre-match price observation.
- Quote validation requires stable fixture/source/bookmaker/market/selection identity, decimal odds greater than 1, timezone-aware quote/retrieval/kickoff timestamps, retrieval strictly before kickoff, a SHA-256 raw-payload fingerprint and a source terms reference.
- A quote is eligible for value analysis only when its quote status is approved and a separate persisted source-licence review approves the exact source and terms version at retrieval time. A quote's self-asserted status is insufficient.
- This contract records evidence only. It does not fetch from a bookmaker, infer missing odds, approve a source, place a bet or authorize execution.
- Added append-only `SourceLicenceReview` decisions with source/terms binding, reviewer and evidence references, reviewed/effective timestamps and optional expiry. Later approvals are not retroactive.
- Added a transport-neutral `OddsSourceAdapter` protocol and batch validator that rejects source identity mismatches and duplicate quote IDs; no provider fetcher is enabled.
- Added `OddsQuoteLedger`, a persistent SQLite ledger with immutable rows, update/delete-blocking triggers, idempotent identical retries, quote-ID collision rejection, point-in-time filtering and licence-gated retrieval.
- Added freshness and coverage diagnostics with fresh/stale counts and bookmaker/market breakdowns; quotes without valid source review are excluded by default.
- Added append-only model value approvals bound to model/version/market/dataset/features and evidence references. Approval records are auditable, but reviewer identity and evidence authenticity still require trusted external governance.
- Added binary-market value diagnostics: complete same-book/source snapshots, proportional de-vigged implied probabilities, model edge, break-even probability, expected return per unit and caller-supplied probability-interval bounds. Proportional normalization is an explicit de-vigging convention, not a universal estimate of true market probabilities. Stale quotes/predictions, missing outcomes and mismatched approvals fail closed.
- Added conservative diagnostics that distinguish positive expected return across the full supplied interval from positive point-estimate-only results; binary uncertainty intervals must be complementary across outcomes.
- Added paper-only portfolio exposure checks for single-position, per-fixture, caller-assigned correlation group, total exposure and bankroll drawdown limits. Rejections are explicit and fingerprinted; no stake sizing or live execution is performed.
- Added a persistent paper-order ledger with idempotency keys, quote freshness/licence/price checks, simulated balance reservations and append-only lifecycle events. Settlement records require a post-kickoff outcome, market-contract validation and source reference; corrections append a new record linked to the latest settlement. Supported settlement states are `won`, `lost` and `void`; the API and SQLite constraint reject unsupported `push`. Source references are recorded but not authenticated. The ledger has no bookmaker transport or live account integration.

## Work Plan 33 — explicit live-execution authorization boundary

- Added `LiveExecutionAuthorization` and `evaluate_live_execution_gate` as a default-deny readiness diagnostic. Every authorization input defaults to false; operator authorization requires an auditable reference.
- The gate remains hard-blocked by `live_execution_implementation_not_available`, even if a caller supplies every external approval flag. `LIVE_EXECUTION_IMPLEMENTED` is deliberately false in this release; the module has no bookmaker transport, account access, or order-placement path.
- The result records blockers and a deterministic audit fingerprint. These inputs are assertions supplied by a caller, not independently authenticated approvals. This gate is not production authorization and does not change the paper-only operating mode.

## Remaining gates

- Validate the provenance and statistical basis of caller-supplied probability intervals; no uncertainty interval is inferred from point predictions.
- Independently authenticate model approvers/evidence outside this data contract. Persisted approval records are audit records, not cryptographic attestations.
- Add provider-specific parsers only after source terms review and approval; no live transport is enabled by this phase.
- Correlation groups are caller-assigned and not statistically inferred; a validated correlation model remains a separate requirement.
- Settlement-source authentication now has a fail-closed verifier contract in `omegaplus_engine.odds.settlement_evidence`: canonical settlement claims are SHA-256 bound to source identity, source record, key ID, signature and timestamps. A missing verifier, identity mismatch, digest mismatch, future signature time or invalid signature blocks verification. This is a protocol boundary only: no provider keys, trust store, cryptographic verifier, or automatic settlement integration is shipped; legacy `record_settlement` remains provenance-referenced but unauthenticated.
- Reconcile financial results/payouts only after explicit market payout terms are defined. The current paper ledger does not calculate bankroll P&L; no payout rules are inferred.\n- Keep paper execution separate from live execution; live execution requires distinct explicit authorization.
