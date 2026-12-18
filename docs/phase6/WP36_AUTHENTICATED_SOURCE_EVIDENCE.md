# Phase 6 — Work Plan 36: Authenticated Source Evidence

**Status:** Design baseline committed; implementation and provider integration remain pending.  
**Operating mode:** Research and paper-only. No bookmaker credentials, wagering, order placement, payout transfer, or production model promotion is authorized by this work plan.

## Objective

Ensure that every external fixture, result, odds quote, lineup, injury, and market observation can be traced to an identified source and verified against a documented trust policy before it is eligible for downstream research.

Authentication is not the same as truth: a valid signature proves control of a signing key and integrity of signed bytes, not that a provider's claim is factually correct. Provider reliability, cross-source agreement, freshness, and chronological availability remain separate checks.

## Evidence envelope

Each retrieved observation must be wrapped in a versioned envelope containing:

- `schema_version` and stable `evidence_id`;
- `provider_id`, provider account/tenant identifier where applicable, and endpoint or dataset identifier;
- provider-native record identifier and record version where supplied;
- `retrieved_at_utc`, provider publication/update timestamp when supplied, and event-effective timestamp where applicable;
- canonical payload digest (SHA-256) and the exact canonicalization profile/version;
- authentication method and verification result;
- key identifier, signature algorithm, signature, and signed-byte scope when the provider supports signed responses;
- transport security metadata and request correlation ID, excluding secrets and personal data;
- parser/normalizer version and resulting canonical-record identifiers.

Raw provider responses must be retained immutably where licensing and privacy terms permit. If raw retention is prohibited, retain the permitted digest, minimal audit metadata, and a reference to the provider record. Never fabricate missing timestamps or provider identifiers.

## Trust and verification policy

1. Use TLS with certificate validation for transport. Never disable certificate checks to make a provider integration work.
2. Prefer provider-signed payloads or documented authenticated API responses. API-key authentication identifies an account but does not independently prove payload integrity.
3. Maintain a provider trust registry with provider identity, approved authentication methods, key IDs, public keys/certificates, allowed algorithms, activation time, expiry, revocation time, and provenance of each trust decision.
4. Reject unknown keys, revoked/expired keys, unsupported algorithms, malformed signatures, digest mismatches, and signatures over an unexpected byte scope.
5. Do not silently downgrade from signed evidence to unsigned evidence. A downgrade requires an explicit provider-specific policy and must be labelled lower assurance.
6. Keep provider trust separate from provider quality scoring. A correctly authenticated source can still be wrong, stale, incomplete, or biased.
7. Do not store API secrets, private signing keys, bearer tokens, or credentials in Git, logs, evidence envelopes, or test fixtures.

## Key lifecycle

- Trust roots and public verification keys are provisioned through a reviewed administrative process, never learned automatically from an untrusted response.
- Key rotation supports a bounded overlap period with explicit not-before and not-after times.
- Revocation takes effect immediately for new verification. Historical verification records retain the key ID and the trust-registry snapshot/version used at verification time.
- Unknown-key and key-fetch failures fail closed; they do not trigger trust-on-first-use.
- Private keys remain with the provider or a managed secret/key service. The engine stores only public verification material where possible.

## Failure handling

| Failure | Required behaviour |
|---|---|
| Timeout, DNS, TLS, or provider outage | Mark retrieval unavailable; bounded retry with backoff; preserve prior evidence and report staleness |
| HTTP 401/403 | Mark authentication/authorization failure; do not retry indefinitely; alert without exposing credentials |
| Rate limit / HTTP 429 | Respect provider retry guidance; bounded backoff; do not substitute fabricated data |
| Invalid signature or digest mismatch | Quarantine the observation; emit a high-severity integrity event; no downstream eligibility |
| Unknown, expired, or revoked key | Fail closed and quarantine; require reviewed trust-registry update |
| Malformed or schema-incompatible payload | Preserve permitted raw evidence; mark parse failure; do not partially publish a record |
| Missing or implausible timestamps | Mark chronology unverified; exclude from time-sensitive training and backtests |
| Conflicting providers | Preserve each claim independently; flag conflict; apply no silent majority overwrite |
| Duplicate/replayed response | Detect using provider record/version, digest, and retrieval metadata; retain idempotent audit outcome |

Retries must be bounded and idempotent. A failed retrieval must never be represented as a successful empty result. Stale cached data may be served only with its original timestamps and an explicit stale status.

## Eligibility states

Use explicit states rather than a boolean:

- `received`: bytes received, not yet verified;
- `authenticated`: source identity/authentication passed;
- `integrity_verified`: signature/digest verification passed where supported;
- `parsed`: schema and normalization passed;
- `chronology_verified`: publication/effective/retrieval chronology is usable;
- `corroborated`: cross-source checks meet the applicable policy;
- `quarantined`, `rejected`, or `stale`: not eligible for normal research ingestion.

A source without cryptographic payload signing may reach `authenticated` under an explicitly documented API-authentication policy, but must not be labelled `integrity_verified` unless integrity was independently verified.

## Audit and reproducibility

Every verification decision records evidence ID, provider ID, digest, policy version, trust-registry version, verifier version, decision timestamp, result, and machine-readable reason code. Audit events are append-only. Corrections create a new decision referencing the prior event; they do not rewrite history.

The same evidence envelope and pinned trust-registry/policy snapshot must produce a reproducible verification result. Logs must redact secrets and must not contain full authorization headers.

## Implementation sequence

1. Add typed evidence-envelope and trust-registry models with strict validation.
2. Add canonical payload hashing and provider-specific signature-verifier interfaces.
3. Add a deterministic verification pipeline with explicit state transitions and reason codes.
4. Add quarantine storage and append-only verification audit events.
5. Add provider adapter contract tests using generated test keys and synthetic payloads only.
6. Add failure-injection tests for invalid signatures, key rotation/revocation, replay, timestamp gaps, provider outages, 401/403/429, malformed data, and conflicting sources.
7. Integrate one legitimate provider only after its official authentication and licensing documentation has been reviewed and credentials are configured outside Git.
8. Publish operational metrics for verification pass/fail, quarantine volume, provider freshness, retries, and unresolved conflicts.

## Acceptance gates

- No unsigned or unauthenticated record is silently upgraded to a verified state.
- Unknown/revoked keys and invalid signatures fail closed.
- Signature verification is bound to a documented canonical byte representation.
- Provider identity, evidence digest, timestamps, policy version, and reason codes are auditable.
- Replays are idempotent and cannot overwrite newer evidence.
- Secrets are absent from source, fixtures, logs, and committed artifacts.
- Provider outages and parse/authentication errors cannot create synthetic observations.
- Unit, integration, and failure-injection tests pass.
- No model-training eligibility is granted until chronology and data-quality gates independently pass.

## Out of scope

This plan does not claim a live provider is connected, does not create or infer provider credentials or signing keys, does not guarantee factual correctness of authenticated claims, and does not authorize live betting or autonomous wagering.
