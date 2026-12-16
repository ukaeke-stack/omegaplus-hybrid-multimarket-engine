# Phase 5 WP33 — Protected Prediction Centre API Contracts

## Scope
Added a framework-neutral HTTP request handler for two read-only GET routes:

- `GET /v1/accounts/{account_id}/prediction-centre/forecasts`
- `GET /v1/accounts/{account_id}/prediction-centre/performance`

This is an adapter contract and handler, not a running web server, deployed API gateway, or configured identity provider. A deployment must mount the handler in a chosen HTTP framework and supply the runtime dependencies.

## Authentication and authorization
- Requires exactly one `Authorization: Bearer <token>` header.
- Token validation is delegated to the WP32 `AccessTokenAuthenticator` and its injected cryptographic verifier.
- The authenticated subject is obtained only from verified token claims; no principal ID is accepted from the URL or query.
- Account membership and roles are looked up again from a trusted server-side `PrincipalDirectory`. Membership claims carried by the token are not used for authorization.
- The trusted directory record must match the authenticated subject, issuer and audience and must not be expired.
- Authorization is default-deny and occurs before forecast/report data access.
- Authentication failure returns 401; account/resource denial returns 403.
- No write, settlement, model promotion or deployment route is exposed.

## Forecast history query
Required: `market_id`, `candidate_id`.

Optional:
- `limit`: integer 1–100, default 50.
- `cursor`: opaque pagination cursor returned by the ledger.

Success response contains `data.items`, `data.next_cursor`, and `data.has_more`.

## Verified performance query
Required: `market_id`, `candidate_id`, `window_start_utc`, `window_end_utc`.

Optional:
- `minimum_samples`: integer 1–1,000,000, default 100.
- `page_size`: integer 1–100, default 100.

Both window timestamps must include a timezone. The response is returned only when the domain read service confirms `settlement_verification = verified_audit_backed`.

## Response status contract
- 200: successful authorized read.
- 400: malformed or unsupported query parameters.
- 401: missing/invalid token or inactive trusted principal.
- 403: authenticated principal lacks account read authorization.
- 404: route or account path is not recognized.
- 405: methods other than GET.

Responses use generic error codes and do not return exception details.

## Remaining deployment requirements
- Select and mount a production HTTP framework/server.
- Configure a real issuer, cryptographic verifier, trusted keys/JWKS and token lifecycle.
- Implement the trusted principal/account membership directory against tenant-aware storage.
- Add request-level access audit, rate limiting, TLS/proxy policy, CORS/CSRF policy as appropriate, observability and deployment health checks.
- Make forecast persistence tenant-scoped. Current ledger queries remain market/candidate scoped, so the adapter's account authorization does not yet create physical per-account data isolation.
- Run CI and integration/security tests against the actual provider and persistence implementation.

No credentials, secrets, external provider or production deployment configuration were introduced.
