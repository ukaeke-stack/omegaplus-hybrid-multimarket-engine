# Phase 8 WP42.2 — Identity and access-control design

**Status:** Design baseline only; not an implemented control.  
**Applies to:** Any future authenticated OMEGAPLUS serving API and operational console.  
**Current boundary:** The repository currently contains a Python research/forecasting engine, a static app prototype, and tests. This document does not imply that a production API, identity provider, tenant database, or authenticated deployment exists.

## 1. Security boundary

The forecasting engine must remain a domain library. Authentication and authorization belong at a future server-side serving boundary. A browser-only check, hidden navigation item, local-storage flag, or client-supplied role is never an authorization control.

Until that boundary exists and passes its acceptance tests:
- Keep the prototype non-production and do not expose private forecast, account, or operational data.
- Do not accept client-supplied `user_id`, `tenant_id`, role, permission, or ownership as proof of access.
- Do not connect this prototype to a production database or shared credentials.
- Do not enable automated wagering, deposits, withdrawals, or execution of user transactions.

## 2. Identity and session contract

A future deployment must use a maintained identity provider or a reviewed server-side authentication implementation. It must not implement custom password cryptography.

Minimum requirements:
1. Verify identity server-side on every protected request.
2. Use short-lived access credentials and rotate/revoke refresh sessions; define expiry and inactivity policies.
3. Store browser sessions in Secure, HttpOnly, SameSite cookies when cookie sessions are used. Apply CSRF protection to state-changing cookie-authenticated requests.
4. Enforce HTTPS; reject insecure production origins and invalid issuer, audience, signature, expiry, or nonce claims as applicable.
5. Support logout that revokes the server-side session, not merely clears browser state.
6. Provide account recovery and MFA policy through the selected identity provider; privileged operators must use MFA.
7. Never log passwords, bearer tokens, session cookies, recovery codes, or raw authentication headers.

The exact provider, token format, cookie domain, and lifetime values are deployment decisions and must be recorded before implementation; this design intentionally does not invent them.

## 3. Role and permission matrix

Roles are server-assigned and scoped. They are not editable by ordinary clients.

| Capability | Anonymous | Member | Analyst | Moderator | Administrator |
|---|---:|---:|---:|---:|---:|
| Read public demo content | Yes | Yes | Yes | Yes | Yes |
| Read own account/profile | No | Yes | Yes | Yes | Yes |
| Read tenant-private forecasts | No | Own tenant only | Assigned tenant only | No by default | Only through audited support grant |
| Create private forecast notes | No | Own tenant | Assigned tenant | No | No by default |
| Review abuse/security reports | No | No | No | Assigned queue | Yes |
| Manage users and tenant membership | No | No | No | No | Yes |
| Change system configuration | No | No | No | No | Yes, with re-authentication and audit |
| Export tenant data | No | Own permitted data | Explicit assigned scope | No | Audited, approved scope |

**Default deny:** Any capability not explicitly granted is denied. Moderator status does not imply access to private forecasts. Administrator access to customer data is exceptional, time-bound, justified, and audited.

## 4. Tenant isolation rules

Tenant identity must be derived from the authenticated server-side principal and validated membership, never trusted from request payloads.

For every tenant-scoped read or write:
- Resolve the principal and active tenant membership server-side.
- Apply tenant scope in the service layer and database query; do not rely on UI filtering.
- Include tenant scope in background jobs, cache keys, object-storage paths, exports, and audit events.
- Reject cross-tenant object identifiers even if the caller guesses a valid ID.
- Make bulk operations and pagination preserve the same tenant predicate.
- Ensure logs and metrics do not expose another tenant's personal or forecast data.

If row-level security is adopted, enable it on every tenant table, use non-owner application roles, and test policies through the same database role used by the application. RLS supplements rather than replaces service-layer authorization.

## 5. API authorization contract

Every future route must declare one of: public, authenticated, tenant-member, scoped-analyst, moderator, or administrator. Routes without a declaration fail closed.

For each protected operation:
1. Authenticate the caller.
2. Resolve active account, tenant membership, and server-side permissions.
3. Validate resource ownership and tenant scope.
4. Validate request schema and reject unexpected privilege-bearing fields.
5. Perform the operation within a transaction where consistency requires it.
6. Emit a security audit event for privileged or sensitive actions.
7. Return non-disclosing errors; do not reveal whether another tenant's resource exists.

Use 401 for missing/invalid authentication and 403 for authenticated callers lacking permission, unless a resource-privacy policy intentionally returns 404. Never accept authorization decisions from client state.

## 6. Required regression tests

Before any protected endpoint is released, tests must demonstrate:
- Anonymous access is denied for every protected route.
- Member A cannot read, mutate, list, export, or infer Member B's tenant resources.
- Forged tenant IDs, user IDs, roles, and permission fields have no effect.
- Revoked, expired, malformed, wrong-audience, and wrong-issuer credentials are rejected.
- Logout and administrative revocation invalidate active sessions according to policy.
- CSRF protections work for cookie-authenticated state changes.
- Moderator permissions do not grant forecast/customer-data access.
- Administrative support access requires a reason, scope, expiry, and audit record.
- Background jobs, caches, exports, and storage enforce tenant scope.
- Pagination, filters, batch endpoints, and error paths do not bypass authorization.

Tests must use at least two isolated tenants and the production-equivalent database role. Unit tests alone are insufficient; include integration tests at the HTTP and persistence boundaries.

## 7. Implementation gates and ownership

| Gate | Required evidence | Status |
|---|---|---|
| Select identity provider and document threat model | Reviewed architecture decision | Not started |
| Define account, tenant, membership, and permission schema | Migration + schema review | Not started |
| Implement server-side authentication/session lifecycle | API implementation + integration tests | Not started |
| Implement default-deny route and service authorization | Route inventory + negative tests | Not started |
| Enforce tenant isolation in persistence/jobs/exports | Two-tenant integration suite | Not started |
| Complete security review and deployment verification | Review record + runtime evidence | Not started |

No item above is complete merely because this design document exists. WP42.2 is a design deliverable; production security remains blocked until the serving API and deployment are implemented and independently tested.
