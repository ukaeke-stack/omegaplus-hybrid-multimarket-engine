# WP48 — Durable Provider Poll Outcome Audit

## Problem
The polling registry persisted current health state and quarantine transitions, but retryable failures were represented only by the latest `last_error` and failure counter. Repeated timeouts or transient HTTP failures therefore overwrote the prior operational history.

## Change
Every lease completion now appends one immutable event to `provider_poll_events`:
- `poll_failed` with a bounded, sanitized error code;
- `poll_succeeded` with reason code `ok`.

Events include the actor and UTC occurrence timestamp. Existing append-only database triggers prevent updates and deletes. The existing health row remains the fast current-state view.

## Retry behavior
The existing bounded exponential backoff is unchanged. A failed poll increments the consecutive-failure counter and schedules the next attempt within the configured maximum. A successful poll resets the counter and schedules the normal interval. Quarantine remains a separate explicit-review path.

## Failure and privacy handling
The event stores only a short error code, not exception text, response bodies, request headers, tokens, or credentials. This preserves diagnostic history without turning the audit log into a secret-bearing payload store.

## Scope
This adds auditability; it does not add a network timeout to arbitrary synchronous adapters. Concrete adapters must enforce their own finite HTTP connect/read timeouts. No provider approval, data rights, polling allowlist, model promotion, or wagering permissions are changed.
