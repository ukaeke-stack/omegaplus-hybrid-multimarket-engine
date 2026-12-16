# Phase 5 WP32 — Authentication and Account Authorization Contracts

## Implemented
- Added a framework-neutral access-token authentication service that accepts claims only from an injected cryptographic verifier.
- Enforces configured issuer and audience, non-empty subject, mandatory unexpired exp, valid nbf, and structurally valid account-membership claims.
- Normalizes account memberships into immutable principal records.
- Added a default-deny account read authorizer. Forecast-history and verified-performance reads require membership in the requested account with an allowed read role; unknown resources, unknown principals and non-member accounts are denied.
- Tests cover verifier rejection, missing token, issuer/audience mismatch, expiry, not-before, malformed subject/membership, account isolation and unknown resources.

## Critical security boundary
This is NOT a complete deployed authentication integration. The repository has no configured identity provider, JWT library, issuer, signing keys/JWKS, token transport or principal directory implementation. No cryptographic verifier or identity credentials are supplied by this change. The AccessTokenVerifier adapter must validate signatures using an explicit algorithm allow-list, trusted issuer keys, token type and key rotation policy. The directory must be backed by trusted server-side membership records. Never accept membership claims from unsigned or client-created data.

The normalized principal is an application object, not a substitute for signature verification. Runtime composition must ensure only AccessTokenAuthenticator receives raw bearer tokens and only verified principals enter the trusted directory. Token revocation, refresh/session lifecycle, MFA, rate limiting, HTTP 401/403 mapping, access audit and tenant-scoped forecast storage remain integration work.

No secrets, issuer URLs, tokens or keys were added. No HTTP framework or provider was selected without an established project dependency or user decision.

## Verification status
Tests are committed for CI. They have not been executed in this development step. Merge and production deployment remain separate approvals.
