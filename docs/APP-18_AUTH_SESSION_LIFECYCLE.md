# APP-18 — Authentication session lifecycle contract

## Objective
Specify and test a fail-closed, in-memory session boundary for a future approved identity provider. This does not implement login, token issuance, refresh, or backend authorization.

## Contract
- Session establishment accepts only an opaque token, bounded subject identifier, expiry timestamp in the future, and a bounded list of role labels.
- The access token remains in module memory only. Public snapshots never contain it.
- Expiry is checked whenever session state or a token is read; expiry clears the token and changes state to `expired`.
- Logout clears credentials and returns to `anonymous`; explicit revocation clears credentials and records `revoked`.
- A generation counter changes on establishment, expiry, logout, and revocation so future consumers can detect stale session views.
- Local role checks are presentation hints only. They are not authorization; every protected operation must be authorized by the server.
- No refresh flow is inferred. A future identity-provider adapter must be separately approved and explicitly injected.

## Integration boundary
The module is not loaded by `index.html`, has no network or browser-storage dependency, and does not connect to APP-17 automatically. APP-17 still requires an injected token provider. No credentials are persisted or embedded in the prototype.

## Verification
Run `node --test tests/app-prototype/*.test.js`. The new contract tests cover initial state, valid and invalid establishment, token non-disclosure, expiry, logout, revocation, role-hint behavior, and absence of network/storage dependencies.

## Blockers and limitations
API-1 approval, a real identity provider, server-side authorization rules, secure cookie/token transport decisions, refresh/re-authentication policy, threat modelling, and security review remain outstanding. This client-side state machine is not an authentication or security control by itself.
