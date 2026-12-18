# WP59 — Quarantine review input hardening

## Change
Quarantine recovery rejects reviewer identities and review reasons longer than 120 characters rather than silently truncating audit data. Values are trimmed before authorization and audit recording. The authorizer must return literal boolean True; missing, negative, non-boolean, or raising authorization checks fail closed. Authorization exceptions become PermissionError while retaining the original exception as the cause.

## Verification
Regression tests cover an unavailable identity service, oversized reviewer/reason fields, and consistent normalized values between authorization and the append-only audit event.

The authorizer remains an injected boundary, not a production identity provider. No live provider or production deployment is included.
