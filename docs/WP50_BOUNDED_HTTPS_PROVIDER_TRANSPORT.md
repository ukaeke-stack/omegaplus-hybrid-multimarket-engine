# WP50 — Bounded HTTPS Provider Transport

## Delivered boundary
- Added a standard-library HTTPS JSON transport for provider adapters.
- Requires HTTPS URLs without embedded credentials or fragments.
- Rejects redirects rather than forwarding credentials or requests to an unreviewed destination.
- Applies a finite socket timeout to the blocking request/read operation.
- Caps response bodies (default 2 MB; hard maximum 10 MB).
- Accepts only GET/POST and validates single-line header values.
- Maps HTTP status, timeout, and connection failures to bounded exceptions without including response bodies or credential-bearing details.
- Rejects malformed UTF-8/JSON and oversized responses before callers can normalize or persist them.

## Important limitations
This is a reusable transport primitive, not a provider integration. No provider URL, credential, rights grant, allowlist entry, or capture authorization is created. A concrete adapter must call this helper and retain its own provider-specific contract tests. The socket timeout bounds blocking socket operations; it is not a hard end-to-end deadline for arbitrary adapter code. The scheduled poller still cannot forcibly terminate arbitrary Python execution.

## Failure handling
HTTP 408/425/429 and 5xx status errors remain retryable under the existing bounded exponential backoff. HTTP 401/403 stop polling for review. Other mapped schema/integrity errors quarantine the provider. Failed responses are never returned as evidence by this helper and remain excluded from discovery/training by the scheduled cycle.

## Safeguards
No provider is auto-approved, no new data source is enabled, no model is promoted, and no wagering is performed or authorized by this work package.
