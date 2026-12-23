# Reviewer Authentication and Audit Boundary

Status: backend security foundation; not a production-ready web authentication system.

## Implemented controls

- Individual reviewer accounts stored in SQLite.
- Password verifiers use a unique random 16-byte salt and PBKDF2-HMAC-SHA256 (310,000 iterations, 32-byte output).
- Password input is bounded to 14–1,024 characters at account creation; authentication rejects oversized inputs before key derivation.
- First-administrator bootstrap is one-time and serialized by a SQLite `BEGIN IMMEDIATE` transaction.
- Roles are `viewer`, `reviewer`, and `admin`, with explicit permission sets.
- Authenticated principals are issuer-bound to the account-store instance. A principal from another store or a manually constructed principal is rejected.
- Opaque reviewer sessions can be issued with a 60-second to 24-hour bounded lifetime. A cryptographically random bearer token is returned once; only its SHA-256 digest is stored.
- Session lookup checks expiry, revocation, current account activation and current role on every resolution. Explicit revocation is recorded without retaining the bearer token. Revocation is serialized across independent SQLite store connections so a token can generate at most one successful revocation audit event.
- Permission checks re-read the current account row, active flag, and role. Deactivation or role change invalidates previously issued principals on their next authorization check.
- Account creation revalidates the administrator inside the same SQLite write transaction as the insert, preventing a stale administrator principal from provisioning accounts after deactivation.
- The final active administrator cannot be deactivated.
- Security audit events cover bootstrap, login success/failure, account creation and account activation/deactivation.
- Audit events are exposed only to administrators and are protected against UPDATE and DELETE by SQLite triggers.

## Audit event contents

The append-only event table stores event type, actor username (when known), subject username (when appropriate), outcome, and database-generated UTC timestamp. It never stores passwords, password verifiers, or submitted credentials. Failed attempts for unknown usernames do not create a username subject entry.

The SQLite triggers protect against ordinary application-level mutation. They are not a cryptographic tamper-evident log and cannot protect against a database owner who can alter the database schema or replace the database file. Production audit retention requires independent storage/permissions and operational monitoring.

## Explicit non-goals and production blockers

This module is transport-neutral. It does not implement or authorize:
- HTTP login/logout routes or authenticated admin endpoints;
- HTTP cookie issuance/parsing, secure cookie attributes, session rotation and browser logout routes (the backend now provides opaque expiring/revocable session primitives only);
- CSRF protections, secure cookies, TLS termination or trusted proxy handling;
- network-aware login throttling, lockout policy, or distributed rate limiting;
- password reset, recovery, MFA, invitation, or account deletion workflows;
- a user-facing reviewer queue or admin console;
- external audit anchoring, alerting, or retention policy.

Do not expose the lower-level `reviewer_id`-accepting review helper to a network route. Route handlers must authenticate a user on every request, resolve the current account state, enforce the required permission, and call the principal-based approval service. The application must not trust a reviewer ID, role, or principal serialized and supplied by the client.

## Verification

- Session timestamp inputs are validated consistently: booleans, strings, negative values, NaN and infinities are rejected; invalid authentication timestamps fail closed.
- A session-authorized, bounded provider-candidate listing service enforces `identity_candidates:read` and supports cursor-style pagination scoped to provider, sport and provider namespace. It remains an application service, not an exposed HTTP route.
- Provider identity approval has a transport-neutral session entry point. It rejects expired, revoked and deactivated sessions and derives reviewer identity from the current stored account.
- Audit retrieval now has a session-based application-service method. It resolves a live session and rechecks current administrator permission before returning events; viewer and reviewer roles cannot read the audit trail.
- Session resolution and audit authorization/read now share a SQLite read transaction, preventing a concurrent revocation or role change on another connection from slipping between those checks.
- Candidate pagination now reports an explicit `has_more` flag and only returns a continuation cursor when another scoped candidate actually exists; an exactly full final page no longer advertises an empty follow-up page.
- Regression coverage includes candidate pagination, namespace isolation, session expiry and revocation, audit permission denial, and administrator deactivation.
- HTTP cookie parsing, CSRF validation, rate limiting and route exposure remain unimplemented.
- The reviewer authentication test suite also covers one-time and concurrent bootstrap, password validation, role permissions, forged/foreign principals, disabled-account denial, stale-principal revocation, last-administrator protection, append-only audit triggers and opaque session invalidation.


The feature remains a backend foundation. It must pass a dedicated application security review before public deployment.
