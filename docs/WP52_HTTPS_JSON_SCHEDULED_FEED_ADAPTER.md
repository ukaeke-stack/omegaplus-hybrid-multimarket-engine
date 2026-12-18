# WP52 — HTTPS JSON Scheduled Feed Adapter

## Delivered
- Added `HTTPSJSONMarketFeedAdapter`, implementing the scheduled adapter's timeout-aware offer-fetch contract.
- Routes provider JSON requests through WP50's HTTPS-only transport, forwarding the scheduler's finite timeout and configured headers.
- Keeps provider-specific JSON parsing injected and testable; the adapter does not guess vendor schemas.
- Supports a separately configured snapshot endpoint/parser for ledger-enabled capture.
- Requires snapshot URL and parser to be supplied together; snapshot calls fail closed when absent.
- Does not suppress transport or parser errors, allowing the existing scheduler failure classifier, backoff, quarantine, and audit trail to handle them.

## Deployment boundary
This is an integration seam, not a live provider configuration. It does not select endpoints, create credentials, approve data rights, add allowlist entries, grant capture authorization, or activate a provider. A deployment must supply independently reviewed endpoint configuration, minimum permitted credentials, a provider-specific parser, and contract tests before use. The scheduler's allowlist and candidate-review checks remain authoritative.

## Validation
Unit tests verify timeout/header forwarding, distinct offer and snapshot paths, paired snapshot configuration, missing snapshot fail-closed behavior, and propagation of transport/parser errors. CI results must be checked before this work package is considered complete.

## Safeguards
No provider is activated, no evidence is accepted without existing scheduler/capture validation, no model is promoted, and no wagering is performed or authorized.
