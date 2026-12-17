# Phase 5 WP42 — Account-bound result consensus writer

## Implemented

- Adds `AccountBoundResultConsensusWriter`.
- Reads the fixture mapping only through `get_fixture_binding_for_account(account_id, forecast_id)`.
- Requires every input to be an `AccountAuthenticatedFinalResult` with exact FT status and exact fixture identity.
- Requires distinct authenticated payload hashes, configured trusted source IDs and distinct independence groups.
- Reconciles exact fixture identity and exact full-time score through the existing `reconcile_result_sources` policy.
- Writes only through `record_verified_settlement(account_id, forecast_id, ...)`, whose SQL transaction binds the audit row to the account-owned publication and enforces append-only semantics.
- Stores structured provenance JSON including account/forecast, fixture-binding fingerprint, consensus fingerprint, policy version, source IDs, independence groups and authenticated payload hashes.
- Settlement ID is deterministic for exact account/forecast/consensus retries.
- Over 2.5 outcome remains derived by the ledger from the final score.

## Limits

This writer consumes normalized evidence; it does not itself fetch HTTP responses or authenticate HMACs. Provider-specific normalizers remain responsible for proving that FT status, score and fixture fields were derived from each signed raw payload. The caller supplies `settled_at_utc`; it must come from a trusted result-finalization timestamp, not an arbitrary client clock. The existing performance API's verifier interface is not enabled by this writer: a separate audit reader/verifier must validate persisted provenance and produce the exact audit proof contract. WP39's disabled verifier remains the default.

## Validation

Added tests for account isolation when identical forecast IDs exist across accounts, fixture mismatch, missing binding, duplicate sources, score disagreement and idempotent retry. Tests have not been executed in this environment; CI must validate them.
