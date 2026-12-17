# Phase 5 WP39 — Trusted account settlement verification gate

## Outcome

The current repository has a credible authenticated-result path for shared
shadow settlement, but it does **not** have the account-to-fixture ownership
link required by Prediction Centre publication reporting. WP39 therefore adds
an explicit deny-by-default verifier rather than adapting shared shadow audit
rows and falsely labeling them account-owned.

## Existing capabilities inspected

- `HMACResultEvidenceVerifier` authenticates exact provider response bytes
  only for providers with a documented HMAC contract.
- `ImmutableResultEvidenceStore` retains authenticated raw evidence and
  signature provenance append-only.
- `AuthenticatedResultNormalizer` converts stored provider evidence into
  canonical match records.
- `ResultSourceTrustPolicy` and `reconcile_result_sources` enforce configured
  source identities, independent upstream groups, and exact fixture/score
  consensus.
- `VerifiedResultSettlementService` writes shared shadow settlement events.
  Its event identity is based on market, candidate, match, and consensus; it
  is not an account publication audit and does not carry an authoritative
  account-to-forecast mapping.

These components do not establish that a canonical match is the fixture
referenced by a particular account's immutable forecast. A match ID alone is
not sufficient proof of ownership.

## Implemented safeguard

`DisabledAccountSettlementVerifier` implements the WP38 verifier interface
and always raises `AccountTrustedSettlementVerificationUnavailable` after
validating request shape. It can be injected explicitly to keep the
performance-report endpoint fail-closed until a production verifier exists.
It never reads shared shadow audit events.

## Required work before enabling account performance reports

1. Bind the canonical fixture identity to the account-owned forecast at
   publication time using a trusted, reviewed fixture identity (canonical
   match ID, competition, home/away orientation, and kickoff).
2. Persist that binding immutably with account and forecast identity; reject
   ambiguous or changed bindings.
3. Re-verify selected raw provider evidence through the configured
   authentication and normalization pipeline. Provider-specific HMAC is
   permitted only where the provider documents that signing contract; other
   providers need their own authenticated transport boundary.
4. Reconcile the exact fixture and final full-time status from the required
   number of independent upstream groups. Reject stale, in-progress,
   abandoned, postponed, mismatched, or conflicting records.
5. Write an append-only account-owned settlement audit row containing account,
   forecast, settlement, canonical fixture, final score, source/evidence IDs,
   independence groups, policy version, consensus fingerprint, provider
   timestamps, retrieval timestamp, and immutable audit fingerprint.
6. Enforce account predicates in every query and test identical fixture IDs
   and forecast IDs across two accounts.
7. Inject the concrete verifier into WP38 only after the above integration
   and end-to-end tests exist.

## Current release gate

The authenticated provider evidence and consensus code must not be represented
as proof of account publication ownership. Until the mapping and account-owned
audit writer are delivered, verified account performance must remain
unavailable. Over 2.5 remains the only supported publication market.
