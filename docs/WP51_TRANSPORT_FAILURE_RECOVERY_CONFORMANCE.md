# WP51 — Transport Failure Recovery Conformance

## Scope
Exercise the WP50 `ProviderHTTPError` output through the existing scheduled discovery failure policy. This closes a gap between unit-testing HTTP error normalization and verifying the scheduler's operational response.

## Verified policy expectations
- HTTP 408, 425, 429, and 5xx: retry using the existing bounded exponential backoff.
- HTTP 401 and 403: stop and quarantine for explicit review; do not retry with potentially invalid credentials or permissions.
- HTTP 404 and 422: quarantine as provider endpoint/schema or request-contract failures.
- Every failed poll produces no market discoveries, no registry entries, and no training dispatch.

The tests assert provider poll outcome, error code, quarantine/backoff state, and absence of downstream evidence.

## Boundaries
This remains a conformance test against the transport exception contract. It does not create a live provider adapter, infer provider rights, change allowlists, or enable a data source. Provider-specific adapters must still call the bounded transport and test their own payload mapping and authentication behavior.
