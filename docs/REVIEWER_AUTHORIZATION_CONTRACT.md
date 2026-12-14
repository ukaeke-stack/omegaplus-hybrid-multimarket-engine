# Trusted Reviewer Authentication and Authorization Contract

Status: design contract; not an implemented authentication system.

## Purpose

The research approval registry currently records a human-readable actor label. A label supplied by a caller is audit metadata, not proof that the caller is the person named. This contract defines the boundary required before approval, rejection, or revocation can be treated as an authorized human decision.

## Trust boundary

1. Authentication is performed by a trusted identity provider or a separately maintained application authentication service.
2. The API validates the presented credential on every protected request. It must validate signature, issuer, audience, expiry, not-before time, and the expected signing algorithm. It must reject unsigned tokens, algorithm substitution, malformed claims, expired credentials, and unknown issuers.
3. Authorization derives from server-controlled identity claims and current role assignments. A request body, query parameter, header supplied as an actor label, or job payload must never grant reviewer privileges.
4. The server maps the validated immutable subject identifier to a reviewer principal. Display name and email are metadata only and must not be used as stable authorization identifiers.
5. The registry receives a server-constructed audit principal, not a caller-selected actor string.

## Minimum permissions

| Permission | Meaning |
|---|---|
| `hypothesis:read` | Read hypothesis proposals and decision history |
| `hypothesis:review` | Approve or reject a pending hypothesis |
| `hypothesis:revoke` | Revoke a currently active approval |
| `hypothesis:admin` | Manage reviewer role assignments; separate from ordinary review |

Default deny applies. Read access does not imply review access. Review access does not imply role administration. Revocation requires an explicit permission and a non-empty reason.

## Required request behavior

- Approval and rejection endpoints require an authenticated principal with `hypothesis:review`.
- Revocation requires `hypothesis:revoke`.
- The server ignores or rejects any client-supplied `actor`, `reviewer_id`, `role`, or equivalent identity/permission override.
- The audit event records the immutable principal subject, the identity-provider issuer, the permission used, the decision, the reason, and a server-generated UTC timestamp.
- If human-readable actor names are retained for display, they are copied from validated identity claims and are not authorization inputs.
- Authorization and the state transition must be enforced together at the service boundary; a UI check is never sufficient.
- Background workers cannot create human approval events. Worker/service identities must be distinct from human reviewer principals and cannot satisfy human-review requirements.
- Approval expiry remains an independent constraint. Authentication does not bypass expiry, revocation, proposal fingerprint checks, or atomic result acceptance.

## Audit and operational controls

- Use immutable subject IDs and preserve issuer identity to avoid collisions between identity providers.
- Record correlation/request IDs and authentication/authorization outcomes without logging bearer tokens or secrets.
- Return 401 for missing or invalid authentication and 403 for authenticated callers lacking permission. Do not disclose whether a protected hypothesis exists before authorization where that would leak sensitive data.
- Role changes must be auditable and take effect according to a documented cache/refresh policy. High-risk permission grants should require a separate administrative action.
- Protect reviewer accounts with the identity provider's available MFA and account-recovery controls.
- Keep signing keys and provider credentials in deployment secret storage; support key rotation and a bounded overlap window.
- Apply rate limits and alert on repeated authentication failures and unusual review/revocation activity.

## Implementation sequence

1. Identify the actual serving framework, deployment boundary, and identity provider; do not select one by assumption.
2. Define a typed authenticated-principal object created only by trusted authentication middleware.
3. Add authorization checks to the service methods that mutate review state.
4. Change the registry audit contract to accept a server-issued principal identifier and issuer, while retaining a compatibility migration for historical actor strings.
5. Add endpoint and service tests for unauthenticated, invalid-token, expired-token, wrong-audience, wrong-issuer, missing-role, forged-actor, worker-identity, and authorized-review cases.
6. Add role-revocation, key-rotation, audit-redaction, and concurrent review/revocation tests.
7. Verify the deployed configuration and secret handling before enabling reviewer actions.

## Acceptance criteria

- No request-controlled field can impersonate a reviewer or grant a permission.
- Every review-state mutation is attributable to a validated principal and an explicit permission.
- Invalid or absent credentials fail closed; authenticated users without the required permission are denied.
- Workers and system identities cannot generate human approval decisions.
- Existing approval-expiry and atomic-acceptance invariants continue to pass.
- Historical events remain readable and are not silently rewritten during migration.
- Tests exercise the actual service/API boundary, not only isolated helper functions.

## Explicit non-goals

This document does not choose an identity provider, define a token format, claim that authentication exists, or authorize deployment. Those decisions require inspection of the actual API and runtime configuration.
