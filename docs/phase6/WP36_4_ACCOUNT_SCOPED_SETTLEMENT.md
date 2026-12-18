# WP36.4–36.6 — Account-Scoped Forecast and Result Settlement

## Scope

This increment adds an account-isolated forecast ledger and a settlement path that accepts only authenticated final-result evidence, reconciles independent sources, and records a verified settlement against a reviewed fixture binding.

## Components

- `AccountScopedForecastLedger`: account-scoped published forecasts, immutable publication records, replay protection, account-bound fixture bindings, stable scoped pagination, and verified settlement persistence.
- `HMACResultEvidenceVerifier`: authenticates a raw result response using HMAC-SHA256 over the provider timestamp and exact response bytes. It enforces configured source/key selection and bounded clock skew.
- `AccountAuthenticatedFinalResult`: ties the authenticated response to an explicit FT result, canonical fixture identity, kickoff, and score.
- `AccountBoundResultConsensusWriter`: requires unique trusted source IDs, distinct configured independence groups, exact fixture/score agreement, and an account-scoped reviewed fixture binding before settlement.
- `AccountSettlementAuditVerifier`: compares report evidence to persisted account-scoped settlements and rechecks source trust, independence groups, fixture binding, score-derived outcome, and report completeness.

## Independence is an operator assertion backed by evidence

A different provider ID does not prove a different ownership group, upstream feed, or data pipeline. Every trusted source must therefore have an explicit `source_independence_groups` mapping. Consensus counts distinct configured groups, not merely distinct source IDs.

Operators must establish group assignments from verifiable ownership, licensing, upstream-feed, and data-provenance information. If two services resell the same upstream feed, they must share one group and count as one independent source. Missing group mappings fail closed. The software cannot independently discover corporate ownership or upstream provenance.

## Authentication limits

HMAC verification proves that the response bytes match a locally configured shared secret and timestamp. It does not prove provider identity unless the operator has securely provisioned and bound that secret to the approved provider. HMAC keys are not provisioned by this increment. The verifier does not fetch remote data.

## Settlement limits

This is an account-scoped shadow/paper settlement record. It does not calculate cash payout, profit and loss, or bookmaker account balance. Void, abandoned, corrected-result and partial-settlement contracts remain separate reviewed work. A result is not accepted solely because it is syntactically marked FT: its authenticated payload, canonical fixture, source trust, independent-source consensus, and reviewed fixture binding must all agree.

## Verification boundary

Synthetic tests cover account isolation, idempotency, HMAC tampering, timestamp bounds, fixture/score binding, source trust, distinct independence groups, and report-audit tampering. They do not establish that a real provider is approved, reachable, authentic, legally usable, or independent. No real provider credentials, signing keys, API calls, or bookmaker execution are included.
