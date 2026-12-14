# APP-17 — API integration and authentication boundary

## Objective

Define a fail-closed seam between the static application and a future approved API without connecting a production endpoint or implementing login.

## Implementation

- `api-client.js` is isolated from the prototype page and is not loaded by `index.html`.
- The client uses the fixed route `POST /v1/research-requests`; callers cannot provide an arbitrary route.
- A base URL must be HTTPS and cannot include embedded credentials, query parameters or fragments.
- The client has no default `fetch` or XHR implementation. A transport must be explicitly injected.
- A short-lived access-token provider must be injected. The token is sent only as a Bearer Authorization header and is never persisted by this module.
- Serialization and response validation are injected, keeping the future API schema and response contract under explicit approval.
- A submission requires both an approved API configuration and an explicit per-call `submissionApproved: true` gate. The request must also carry `submission_enabled: true`.
- The current APP-10 research-set schema requires `submission_enabled: false`; therefore current prototype exports cannot pass this submission gate.
- Authentication, transport, server and response errors are mapped to a small safe code/message set. Raw exception strings and backend message bodies are not surfaced.

## Tests

Run:

```bash
node --test tests/app-prototype/*.test.js
```

The new tests cover HTTPS enforcement, required injected dependencies, disabled-by-default behavior, explicit submission gates, Bearer header construction, token-provider failures, transport failures, safe error mapping and malformed response rejection.

## Explicit non-goals and blockers

This increment does not add a login UI, token issuer, session lifecycle, refresh-token flow, account authorization policy, CORS configuration, backend endpoint, production credentials or forecast integration. The client is not loaded by the app shell and no request is sent by normal prototype workflows.

API-1 engineering approval and a real backend contract remain mandatory before enabling submission. The live fixture provider and forecast service remain separate integration blockers. A future implementation must also undergo server-side authorization, threat modelling and security review; client-side gates are not security controls.
