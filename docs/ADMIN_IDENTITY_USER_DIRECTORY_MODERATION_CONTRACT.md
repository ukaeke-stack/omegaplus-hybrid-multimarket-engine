# Admin identity, user directory and moderation contract

## Status

**Design and integration gate only.** This document does not claim that user management or
moderation is implemented. No user-directory or moderation endpoints should be exposed
until the identity and persistence prerequisites below are satisfied.

## Verified repository state

- The Admin API factory requires an injected server-side principal resolver.
- The current authorization principal contains a subject ID, role claims, account scopes,
  active status and MFA/step-up status.
- Existing authorization policy defines `users.read`, `users.suspend` and
  `users.reinstate`; suspend and reinstate require step-up MFA.
- The current lightweight WSGI runtime uses one shared Basic Auth username/password.
  That credential identifies an operator gate, not an individual person or account-scoped
  administrator. It must not be translated into an Admin API `Principal`.
- The browser application is explicitly a static research prototype with illustrative
  data. It is not a user registration, account or session service.
- No canonical user-directory schema, account membership source, moderation-case store,
  appeal workflow or production identity-provider adapter was found in the inspected
  repository.

## Non-negotiable boundary

Do not create a second, competing user identity database inside the prediction engine.
The system that owns user registration and account membership must remain the source of
truth. OMEGAPLUS should consume a verified identity and a narrowly scoped directory /
moderation interface from that system.

The following are not acceptable substitutes:

- Browser-supplied subject IDs, roles, account IDs or MFA flags.
- The shared deployment Basic Auth credential as an administrator identity.
- Email address as a stable primary identity key.
- An in-memory or standalone SQLite user table presented as production user data.
- A moderation action without a durable audit event and an authoritative target lookup.

## Required integration contracts

### 1. Identity provider adapter

A production adapter must resolve a request into a server-verified principal and must
fail closed on missing, expired, revoked, malformed or unverifiable sessions. At minimum,
the adapter must provide:

- Stable subject identity, namespaced by issuer where the upstream identity system
  permits multiple issuers.
- Authenticated account scope derived from verified membership, not from a request
  header alone.
- Active / disabled identity status.
- Authentication time and session identifier (or a non-reversible reference).
- Step-up/MFA verification state and its freshness timestamp.
- A revocation / session-expiry check appropriate to the provider.

The current `Principal` type is an authorization input, not proof of identity. The
adapter is responsible for establishing that proof before constructing it. Account
selection supplied by the browser remains only a selector and must be checked against
verified membership.

### 2. User directory read contract

The owning identity system must expose an account-scoped lookup with:

- Stable subject ID and issuer namespace.
- Account membership and membership status.
- User lifecycle status as defined by the source system.
- Created / updated timestamps with timezone.
- Explicit pagination, stable ordering and bounded page size.
- Search semantics documented for exact identifiers and text fields.
- Field-level minimization: return only fields required by the admin task.

Do not return passwords, password hashes, recovery secrets, access tokens, MFA secrets,
full payment details or unnecessary personal data. Email and phone should be omitted
unless the product owner and privacy review establish a concrete operational need.

### 3. Moderation command contract

Moderation commands must target a canonical subject resolved through the directory
service and must carry:

- Account scope, canonical target subject and expected current record version.
- Action (suspend or reinstate), non-empty reason and case / report reference where
  applicable.
- A caller-generated idempotency key.
- Authenticated actor identity from the server-side principal.
- Step-up/MFA proof fresh enough for the configured policy.

The directory / moderation owner must perform the state transition atomically and return
the authoritative resulting state and version. Repeated idempotency keys must not create
duplicate transitions. A stale expected version must produce a conflict rather than
silently overwrite a newer decision.

The API must not infer suspension from a user report, prediction risk score, automated
model output or an unverified client claim. Automated moderation, if later considered,
requires a separately approved policy and human appeal path.

### 4. Audit contract

Every accepted moderation transition must append an immutable event in the same
transactional boundary as the state change, or use an explicitly designed transactional
outbox when the systems are separate. The event must identify:

- Event ID and schema version.
- Actor subject and account scope.
- Target subject and action.
- Reason / case reference, with sensitive free text minimized.
- Previous and resulting state / version.
- Server-generated UTC occurrence time.
- Idempotency key or a safe digest/reference.
- Request / trace correlation ID.

Rejected attempts may be logged to security telemetry, but must not be represented as
successful moderation events. Audit reads must remain account-scoped and permission
checked. Audit records must not contain credentials, session tokens or unnecessary
sensitive personal data.

## API sequence after prerequisites exist

1. Resolve and verify the administrator session server-side.
2. Resolve the requested account against the verified account memberships.
3. Check `users.read` or the action-specific permission.
4. Resolve the target subject through the authoritative user directory.
5. For a write, enforce fresh step-up authentication, reason, idempotency and expected
   record version.
6. Ask the owning service to perform the transition atomically.
7. Persist / retrieve the authoritative audit event.
8. Return only the minimized result to the browser.

The browser remains a presentation client. It must not make authorization decisions or
claim that a write succeeded before the server confirms it.

## Required test gates

Before enabling any user or moderation route, tests must cover:

- Missing, expired, revoked and invalid identity sessions.
- Cross-account subject lookup and account-header spoofing.
- Role and permission denial for every route.
- Stale or absent step-up proof for suspend / reinstate.
- Unknown target, already-suspended, already-active and conflicting-version cases.
- Duplicate idempotency keys and concurrent state transitions.
- Atomicity between state change and audit event.
- Audit immutability and account isolation.
- PII minimization and rejection of unexpected request fields.
- Browser output escaping and empty / partial API failure states.

## Release blockers

Implementation remains blocked until all of the following are identified and verified:

1. The authoritative user/account system and its owner.
2. The identity provider, stable subject mapping and server-side session verification
   mechanism.
3. The supported directory and moderation APIs (or an approved service adapter).
4. The durable state-transition and audit storage boundary.
5. Privacy, retention, appeal and operator-access policies.
6. Contract tests against a non-production identity and directory environment.

Until then, the Admin Control Centre must continue to label Users & Moderation as
**not connected**. Do not add non-functional controls or mock users that resemble
production accounts.
