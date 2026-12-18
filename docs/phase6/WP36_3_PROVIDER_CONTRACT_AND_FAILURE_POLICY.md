# WP36.3 — Provider Contract and Failure Policy

## Scope

WP36.3 formalizes a provider onboarding contract alongside the existing historical adapter and source registry. It does not add a network client, provider credentials, provider keys, or a live feed.

## Contract gate

`ProviderContract` records:
- Provider identity and operator lifecycle state (draft, pending review, approved, suspended, revoked).
- Official documentation and terms URLs, both HTTPS.
- Authentication mode and, only for signed payloads, an explicit Ed25519 algorithm and supported signature scope.
- Timestamp semantics, schema version and canonicalization profile.
- Explicit request-rate, pagination, record-size and freshness limits.
- An operator approval reference for the approved state.

Only an approved contract with an approval reference is marked eligible for ingestion. This is a local configuration gate, not independent proof that the provider is genuine or that its data is accurate. Operators must independently verify official documentation, terms, signing-key provenance and permitted use before approval. No trust-on-first-use, automatic contract promotion or signature downgrade is implemented.

## Failure handling

`BoundedRetryPolicy` retries only timeout, temporary DNS, rate-limit and upstream 5xx failures. It caps attempts at five and caps backoff delay. A numeric Retry-After value can increase delay only up to the configured cap.

Authentication/permission failures, invalid signatures, unknown keys, schema drift, chronology errors, source conflicts and malformed responses are non-retryable. These should be surfaced to the caller for configuration correction or quarantine; retrying them would hide persistent integrity failures. The policy returns a decision and does not sleep, make requests, or silently switch providers.

## Adapter boundary gate

The contract exposes `require_adapter_eligibility(adapter)`. It refuses adapters unless the contract is approved with an operator reference, and then requires an exact adapter `source_id` match. This prevents accidental use of a pending or differently named adapter. It does not prove the adapter's remote endpoint, credentials, TLS session or upstream data are authentic; those checks remain the responsibility of a future provider-specific implementation.

## Remaining integration

The policy is intentionally separate from the existing `HistoricalMatchAdapter` protocol until a real provider contract is selected and reviewed. A subsequent adapter must connect these decisions to its HTTP client, persist request/response evidence, enforce provider-specific pagination and rate limits, and route integrity failures to quarantine. No real provider is currently approved or connected.

## Test boundary

Tests use synthetic provider metadata and no real provider data, credentials, signing keys or external requests.
