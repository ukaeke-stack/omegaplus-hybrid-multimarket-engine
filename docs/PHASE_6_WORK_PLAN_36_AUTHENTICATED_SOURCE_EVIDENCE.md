# Phase 6 — Work Plan 36: Authenticated Source Evidence

**Status:** PROPOSED DESIGN — implementation not started; not validated or complete.  
**Branch:** `phase6/wp36-authenticated-source-evidence-design`  
**Operating mode:** Paper-only. Live bookmaker execution remains unavailable and disabled.

## Repository findings

The Phase 6 foundation already contains `src/omegaplus_engine/odds/settlement_evidence.py`. It defines:
- immutable `SettlementClaims` and `SettlementEvidence` records;
- canonical JSON settlement claims and a SHA-256 digest;
- a structural `SettlementEvidenceVerifier` protocol;
- `verify_settlement_evidence`, which checks expected source identity, order/settlement identity, payload digest, future signing time, and whether an injected verifier returns exactly `True`.

This is a useful fail-closed interface, but it is **not yet an authenticated trust system**:
- The verifier is supplied by the caller. The protocol cannot establish that the injected implementation is trusted.
- No trusted provider key registry, provider identity registry, cryptographic verifier implementation, key lifecycle, or authenticated ingestion channel is present.
- The evidence contract contains `source_record_id`, `key_id`, `signature`, and `source_reference`, but the module itself does not verify their cryptographic binding; that responsibility is delegated to the unimplemented verifier.
- The current test's `AcceptingVerifier` accepts a hard-coded signature string. It proves dependency injection and control flow, not cryptographic authenticity.
- `PaperExecutionLedger.record_settlement` does not accept `SettlementEvidence` or a verifier. Its docstring explicitly says source references are recorded, not authenticated. It can therefore persist a settlement without invoking the evidence-verification contract.
- Odds quote ingestion stores a caller-supplied SHA-256 fingerprint, but there is no authenticated provider-payload verification gate before value analysis or paper-order preflight.
- `pyproject.toml` has no runtime dependencies. No approved cryptographic dependency or provider-specific signature format was identified in the inspected project files.

## Confirmed gap

There are two separate layers that must not be conflated:

1. **Verifier contract:** a typed interface that can ask an implementation to verify evidence. This already exists for settlement claims.
2. **Trusted verification and enforcement:** an authenticated provider/key trust root, cryptographic implementation, persisted verification decision, and mandatory integration into settlement and odds eligibility. This does not yet exist.

The present implementation must not be described as provider authentication or as secure signature verification.

## Proposed objective

Complete the missing trusted-verification and enforcement layer without inventing provider capabilities or trusting caller assertions. Authenticated evidence must be bound to the exact payload and provider identity, verified against an explicitly provisioned trust root, and required at the point where the engine consumes evidence.

## Proposed implementation boundary

1. Inventory actual candidate providers and their documented evidence formats. Confirm whether each supports signed payloads, authenticated APIs, signed result feeds, or another independently verifiable channel. Do not assume signatures exist.
2. Establish a threat model and provider/key onboarding procedure. Trust roots must be provisioned out-of-band through an auditable process; never trust a key URL or key supplied by the same untrusted payload.
3. Select a maintained cryptographic library only after checking its compatibility, license, deployment support, and dependency policy. Do not implement cryptographic primitives.
4. Replace caller-controlled verifier trust with a controlled application-owned verifier registry/configuration. A caller must not be able to pass an arbitrary verifier and thereby label evidence authenticated.
5. Define provider-specific signed-envelope contracts binding provider identity, key ID, exact raw payload digest, source record ID, fixture/event identity, market/result type, provider timestamp, retrieval timestamp, and schema/version.
6. Verify the exact bytes received. If a provider signs a canonical representation instead, document and test its canonicalization rules. A detached caller-provided digest is insufficient.
7. Validate provider identity, key status, activation/revocation intervals, signature algorithm, signature, timestamps, replay/update identity, and fixture/market scope. Fail closed on unknown or unsupported formats.
8. Persist verification decisions append-only, including evidence fingerprint, provider/key identity, verifier version, decision, reason, and verification time. Retries must be idempotent; changed evidence under an existing identity must be rejected.
9. Integrate enforcement:
   - settlement insertion and corrections must require evidence accepted by the trusted verifier;
   - unverified odds may remain stored for research, but must be excluded from value analysis and paper-order preflight;
   - licence approval remains a separate requirement from authenticity.
10. Keep legacy records explicitly unverified. Never silently upgrade old source references or hashes to authenticated status.
11. Add cryptographic test vectors and adversarial tests: tampering, wrong keys/providers, unknown/revoked keys, expired keys, unsupported algorithms, signature mismatch, payload substitution, replay, identity mismatch, clock boundaries, key rotation, persistence/idempotency, and legacy migration.
12. Run the full test suite and CI against the exact final commit. Document any provider that cannot be authenticated and keep it ineligible for authenticated-only workflows.

## Security and operational constraints

- A SHA-256 digest proves byte equality only when the bytes are independently available; it does not authenticate a publisher.
- A structural Python protocol or a caller-supplied object returning `True` is not a trust root.
- HTTPS transport, source labels, URLs, reviewer IDs, and licence approvals are not substitutes for provider authentication.
- Private signing keys must never be stored in this repository or application database.
- Key rotation and emergency revocation must be append-only and testable.
- Verification failure must fail closed.
- No bookmaker accounts, live order placement, wager transmission, payout calculation, or production betting authorization.
- The WP35 owner waiver is not an independent cryptographic security review and does not waive the need for a sound trust model.

## Acceptance gates

- [ ] Actual provider evidence formats and authentication capabilities documented from authoritative provider specifications.
- [ ] Threat model and trusted key onboarding/rotation/revocation process approved.
- [ ] Cryptographic dependency selected under an explicit dependency and deployment review.
- [ ] Caller cannot supply an arbitrary verifier to promote untrusted evidence.
- [ ] Exact provider payload bytes and all security-relevant envelope fields are cryptographically bound.
- [ ] Provider identity and key validity/revocation are enforced at the relevant evidence time.
- [ ] Unknown, invalid, expired, revoked, mismatched, replayed, or tampered evidence fails closed.
- [ ] Verification decisions are persisted append-only with idempotency and collision protection.
- [ ] Settlement insertion and correction require trusted verification.
- [ ] Unverified odds cannot enter value analysis or paper-order preflight.
- [ ] Legacy records remain unverified and are excluded from authenticated-only workflows.
- [ ] Cryptographic test vectors, adversarial tests, migration tests, and full CI pass on the exact final commit.
- [ ] Live execution remains unavailable and disabled.

## Explicit non-goals

- No automatic provider onboarding or trust-on-first-use.
- No private-key custody or signing service.
- No bookmaker transport or live order execution.
- No claim that HTTPS alone proves publisher authenticity.
- No payout, profit, or bankroll P&L calculation.
- No retrospective authentication of legacy records without independently verifiable original evidence.

## Open decisions before implementation

1. Which specific provider feeds are candidates, and what do their official specifications say about signatures or authenticated access?
2. If a provider does not sign payloads, is there a separate verifiable channel suitable for the intended evidence class, or must that provider remain untrusted?
3. Which maintained cryptographic library is approved for the repository's supported runtime and deployment targets?
4. How are trusted keys provisioned, rotated, revoked, and audited?
5. What replay policy applies to provider corrections and revised match results?
6. Which exact evidence classes are mandatory for each market and settlement source?

**Disposition:** WP36 remains a design proposal. The existing settlement verifier protocol is only an interface; the missing work is trusted verifier ownership, provider-specific authentication, durable verification records, and mandatory enforcement. Do not implement a fake verifier or mark the work complete until those prerequisites are resolved.

## Repository-backed provider inventory (2026-12-17)

A targeted repository search and inspection of the source registry, historical-source assessment, odds quote contract, and odds ledger did **not** identify a configured or approved odds provider or settlement-results provider.

| Source named in repository | Existing stated purpose/status | Authentication conclusion for WP36 |
|---|---|---|
| World Football Database (WFD), v1.0.0 | Candidate historical completed-results baseline; not yet imported/verified; row-level upstream source and licence fields are expected. | The repository assessment does not document signed payloads, provider keys, or an authenticated live API. Not a verified settlement feed. |
| OpenFootball / football.db | Secondary public-domain fixtures/results source; volunteer updates are not guaranteed on a fixed schedule. | No provider signature or authenticated result-feed specification is recorded. Do not treat it as authenticated settlement evidence. |
| football-data.co.uk | Historical results and odds; explicitly not approved for this engine's commercial/AI-training use without permission. | Rights restriction is already a blocker; no authentication specification is recorded. Do not onboard by default. |
| open-matchday | Current CSV feed; stated non-commercial terms and upstream rights remain with source providers. | Rights restriction is already a blocker; no authentication specification is recorded. Do not onboard by default. |

The generic odds contract currently accepts caller-provided `source_id`, `source_record_id`, `raw_payload_sha256`, and terms reference. The ledger persists those values and separately evaluates licence-review history. Neither the quote contract nor the ledger records a provider-authentication decision. A SHA-256 value supplied with the quote cannot establish who published the payload.

### WP36 implementation decision

There is currently no evidence-backed provider against which to implement a real provider-specific signature verifier. Implementing a generic cryptographic wrapper now would create a false sense of security: it would not define the provider's signed bytes, key-discovery/onboarding authority, algorithm, identity scope, correction semantics, or revocation process.

Therefore:
- Keep the provider-specific cryptographic implementation blocked until a real provider and its official authentication specification are selected.
- Do not infer that the historical dataset candidates are valid live odds or settlement sources.
- Keep quote records usable only in explicitly untrusted/research contexts; authenticated-only value analysis and paper-order preflight must remain unavailable until enforcement exists.
- Keep settlements with source references labelled unauthenticated; do not present them as verified provider outcomes.
- No new runtime cryptographic dependency is justified until a provider's documented algorithm and deployment constraints are known.

This is a repository inventory, not an external provider capability audit. The next implementation prerequisite is selection of an actual odds provider and an actual results/settlement provider with official documentation and permitted use for this product.

## Legacy provider trace and official authentication review (2026-12-17)

The legacy migration assessment names `sportmonks-results.js` and `goal-api-results.js` as result-feed modules. Inspection of the legacy `result-sources.js` confirms it imports both modules. This makes Sportmonks and the unidentified "Goal API" implementation leads for investigation only; it does not establish that either source is licensed, configured, or suitable for this engine.

### Sportmonks

Official Sportmonks API 3.0 documentation states that API requests authenticate with a customer API token, supplied either as an `api_token` query parameter or an `Authorization` request header. The token identifies/authorizes the OMEGAPLUS client to call Sportmonks; the documentation reviewed does not describe a provider-signed response envelope or detached signature that OMEGAPLUS can independently verify.

Official references:
- Authentication: https://docs.sportmonks.com/v3/welcome/authentication
- Odds API authentication: https://docs.sportmonks.com/v3/odds-api/getting-started/authentication

**WP36 assessment:** Sportmonks is a plausible commercial odds/results API candidate for authenticated client access, subject to product plan, league coverage, contract/terms, retention and redistribution rights. API-token authentication plus HTTPS is not, by itself, cryptographic proof that an individual response payload was signed by Sportmonks. No response-signature scheme was identified in the official pages reviewed. Do not label these responses cryptographically authenticated publisher evidence unless Sportmonks supplies a documented, independently verifiable response-authentication mechanism or an approved alternative trust procedure is designed.

### "Goal API" legacy module

The legacy code names a module `goal-api-results.js`, but the inspected references do not establish its vendor identity, official product, endpoint, terms, or authentication mechanism. It must not be assumed to mean Goalserve or any other similarly named provider.

**WP36 assessment:** unresolved vendor identity; not eligible for onboarding or authentication implementation until the exact provider and official documentation are identified.

### Consequence

The first provider investigation has narrowed the work but has not cleared the trust gate:
- Sportmonks: identifiable API candidate; official client-token authentication documented; provider-signed response authenticity not established by reviewed documentation.
- Goal API: vendor identity and authentication method unresolved.
- No provider is approved or configured in the OMEGAPLUS odds ledger.
- Do not implement signature verification against invented payload formats.
- Do not treat API credentials, TLS, provider labels, or a local payload hash as publisher signatures.

A provider contract or official technical response confirming response authenticity, correction semantics, data retention, and permitted commercial use is required before provider-specific cryptographic integration can proceed.
