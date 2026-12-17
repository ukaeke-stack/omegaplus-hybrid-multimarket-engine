# Phase 5 WP41 — Account final-result evidence contract

## Outcome

Added a typed boundary between authenticated provider payloads and account-owned settlement verification:

- `AccountAuthenticatedFinalResult` requires a `VerifiedProviderPayload` produced by the existing HMAC evidence verifier.
- It requires exact `FT` status; in-progress, half-time, extra-time, penalties, postponed and ambiguous statuses are not accepted by this contract.
- It compares canonical match ID, competition, home/away orientation and UTC kickoff against the immutable account fixture binding supplied to the normalizer.
- It requires the normalized record's source identity to match the authenticated provider source and rejects retrieval timestamps predating authentication.
- `AccountFixtureResultNormalizer` defines the provider-specific normalization seam.

## Deliberate trust boundary

This is a contract, not a complete account settlement adapter. The repository has an HMAC verifier for exact raw bytes and a separate cross-source consensus function over `MatchRecord`, but the inspected `MatchRecord` has no final-status field. The generic result pipeline does not provide a provider-specific normalizer that proves the signed payload's status, canonical fixture mapping, and score semantics. No account-aware immutable evidence reader/store was found in the inspected pipeline.

Therefore this work does **not** enable `AccountSettlementVerifier`, does not call the shared shadow settlement ledger, and does not claim that a typed object alone proves a provider's semantic correctness. A production implementation must inject a reviewed provider-specific normalizer that derives every field from the authenticated payload, reconcile at least the configured independent source groups, then write an account-owned immutable audit row bound to `(account_id, forecast_id)` and the WP40 fixture binding. The WP39 disabled verifier remains the default.

## Scope

- Over 2.5 remains the only account publication market.
- No migration/backfill or existing forecast mutation.
- No merge or deployment.
- Tests were added; execution and CI status must be checked separately.
