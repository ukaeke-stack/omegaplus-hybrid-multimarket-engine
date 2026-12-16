# Phase 6 — Work Plan 36: Authenticated Source Evidence

**Status:** PROPOSED DESIGN — not implemented, not validated, and not complete.  
**Operating mode:** Paper-only. Live bookmaker execution remains unavailable and disabled.

## Why this work is needed

The current odds and settlement ledgers store source identifiers, source record references, evidence references, and a SHA-256 digest supplied by the caller. Those values provide traceability, but they do not establish who supplied the data or whether the referenced payload was authentic. A caller can currently construct an `OddsQuote` with an arbitrary source ID and a syntactically valid digest. Likewise, settlement accepts a non-empty `source_reference` without verifying the referenced result.

A hash proves integrity only when the bytes being hashed are independently obtained from a trusted source. It does not authenticate the publisher, prove transport origin, or establish that the content is official.

## Proposed objective

Introduce a fail-closed verification boundary for provider-supplied odds and settlement evidence. The boundary must distinguish:
- **Observed:** payload and source reference were received and recorded.
- **Integrity checked:** the digest matches the exact canonical/raw payload bytes retained for verification.
- **Authenticated:** a valid signature or equivalent provider-authentication proof verifies against a locally trusted, explicitly provisioned provider key and an allowed key status at the relevant observation time.
- **Accepted for a specific use:** the authenticated evidence also satisfies source, market, fixture, timestamp, licence, and freshness policy for that use.

No caller-supplied boolean, source label, URL, reviewer ID, or digest alone may upgrade evidence to authenticated.

## Proposed implementation boundary

1. Define immutable provider identity and key records with stable provider IDs, key IDs, public-key material, algorithm identifiers, activation/revocation timestamps, and append-only key lifecycle events.
2. Define a signed evidence envelope binding provider ID, key ID, payload digest, source record ID, event/fixture identity, market or result type, provider timestamp, retrieval timestamp, and schema/version identifier.
3. Verify signatures using a vetted cryptographic library already approved by the repository's dependency policy. Do not invent a signature algorithm or implement cryptographic primitives.
4. Verify that the digest is computed from the exact payload bytes being authenticated. Do not trust a digest detached from the payload.
5. Enforce key validity and revocation at the relevant evidence timestamp; reject unknown keys, unsupported algorithms, malformed envelopes, invalid signatures, stale evidence, and identity mismatches.
6. Persist verification outcomes append-only, including verifier version, key ID, envelope fingerprint, decision, reason, and verification time. Preserve original evidence and all failed attempts.
7. Require authenticated evidence for settlement acceptance. For odds, keep unverified observations recordable for research but exclude them from value analysis and paper-order preflight.
8. Keep licence approval separate from cryptographic authenticity. A valid signature does not grant permission to use a feed; a licence approval does not authenticate its data.
9. Add adversarial tests for payload tampering, digest substitution, wrong provider/key, unknown and revoked keys, signature mismatch, timestamp/key-validity boundary conditions, replay, duplicate IDs with changed envelopes, and unsupported algorithms.
10. Add migration/backward-compatibility behavior: legacy evidence remains explicitly **unverified** and must never be silently promoted.

## Security and operational constraints

- Provider public keys must be provisioned through a documented, auditable trust process. Do not fetch or trust keys automatically from an unverified URL supplied by the same evidence envelope.
- Private signing keys must never be stored in this repository or application database.
- Key rotation and emergency revocation must be append-only and testable.
- Verification failure must fail closed; no fallback to source labels, plain HTTPS URLs, or caller assertions.
- The verifier must not create bookmaker accounts, place orders, transmit wagers, calculate payouts, or authorize production betting.
- The project owner's waiver of an unavailable external reviewer for WP35 does not constitute a cryptographic security review of this proposed work.

## Acceptance gates

- [ ] Approved provider/key trust model and threat model documented.
- [ ] Dependency and algorithm choice reviewed against current project policy.
- [ ] Exact payload bytes are bound to the signed envelope and verified digest.
- [ ] Provider identity and key validity/revocation are checked at the correct time.
- [ ] Unknown, invalid, expired, revoked, mismatched, replayed, or tampered evidence fails closed.
- [ ] Verification decisions are append-only and idempotent with collision detection.
- [ ] Legacy records remain unverified and are excluded from authenticated-only workflows.
- [ ] Odds analysis and paper preflight consume only evidence meeting the required trust policy.
- [ ] Settlement rejects unauthenticated source evidence.
- [ ] Regression, adversarial, migration, and full CI checks pass on the exact final commit.
- [ ] Live execution remains unavailable and disabled.

## Explicit non-goals

- No automatic provider onboarding or automatic trust-on-first-use.
- No private-key custody or signing service.
- No bookmaker transport or live order execution.
- No claim that HTTPS alone proves publisher authenticity.
- No payout, profit, or bankroll P&L calculation.
- No retrospective authentication of legacy records without independently verifiable original evidence.

## Open design decisions before implementation

1. Which provider formats expose verifiable signatures today, and which require a separately authenticated ingestion channel?
2. Which cryptographic library is already permitted by the repository's dependency and deployment policy?
3. What exact canonicalization rules apply per provider format? Prefer authenticating exact raw bytes to avoid ambiguous canonicalization.
4. What constitutes acceptable replay protection for provider event updates and corrections?
5. Which evidence classes are mandatory for each market and settlement source, and what is the explicit fallback when a provider cannot sign?

**Disposition:** This document proposes WP36 scope only. Implementation must not begin by assuming providers support signatures or by inventing trusted keys. Resolve the open decisions and threat model first; then implement the narrowest verifiable contract.
