# Phase 5 WP44 — Explicit account performance verifier wiring

## Integration
Adds a single construction factory for the account performance-report service. By default it injects `DisabledAccountSettlementVerifier`, so the Prediction Centre cannot silently treat account ledger provenance as trusted proof.

## Enablement gates
The concrete `AccountSettlementAuditVerifier` is selected only when both are explicitly true:
1. `enable_trusted_account_settlement_verification`
2. `provider_ingestion_independently_audited`

An active `ResultSourceTrustPolicy` is also mandatory. The second flag is an operator attestation, not an automated audit result. The factory does not validate that attestation or authenticate provider payloads.

## Security boundary
The concrete verifier reads only account/market/candidate-scoped immutable settlement audit rows and verifies provenance against the active policy and account fixture binding. It does not independently fetch provider records, verify provider signatures, or prove normalized scores were derived from signed payloads. The upstream provider-specific normalizer, key lifecycle, source independence configuration, and result reconciliation must be independently reviewed before the operator enables the gate.

## Scope restrictions
- Over 2.5 account publication market only.
- No shared shadow settlement events.
- No automatic activation, environment-variable default, endpoint exposure, merge, or deployment.
- Default remains disabled and fails closed.

## Validation
The WP43 CI run failed during test collection due unterminated fingerprint string literals in two pre-existing test modules. This WP fixes those literals and adds factory configuration tests. New CI results must be checked before merge.
