# WP55 — Scheduled poll recovery and evidence integration

## Scope

Exercise the production scheduler path across a transient provider HTTP failure,
bounded retry backoff, subsequent successful HTTPS JSON fetch, validation,
authorized observation capture, market discovery, and durable poll audit events.

## Assertions

- A simulated HTTP 503 is classified as retryable and creates a failed poll event.
- Failed transport output is not parsed, captured, discovered, or dispatched.
- The scheduler does not retry before the bounded backoff window.
- A later successful response passes through the typed adapter and authorized
  capture boundary into the append-only ledger.
- The ledger retains exact response bytes, SHA-256, status, and source record ID.
- The audit stream records failure then success; health counters reset after success.

## Limitations

The transport is injected and deterministic. This test does not contact a real
provider, validate real provider terms, or authorize live collection. Provider
approval, rights review, real endpoint parser tests, and production credentials
remain separate prerequisites.
