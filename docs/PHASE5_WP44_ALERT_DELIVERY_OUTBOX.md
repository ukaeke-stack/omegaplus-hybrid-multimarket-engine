# Phase 5 WP44 — Alert Delivery Outbox and Retry Worker

## Delivered

- Durable outbox populated idempotently from sanitized scheduler alert events.
- Bounded claim batches, delivery leases, lease-token fencing and expiry recovery.
- Exponential retry delay with a configurable cap and bounded attempts/dead-letter state.
- Injected notifier protocol receives a stable idempotency key.
- Delivery error persistence stores only a stable exception class code, never exception text.
- Counts for pending, sending, sent and dead-letter events.

## Delivery semantics and security

Delivery is **at-least-once**, not exactly-once. A process may crash after a remote provider accepts a notification but before local acknowledgement. The notifier adapter must use the supplied idempotency key to deduplicate remote sends. Stale workers cannot acknowledge or reject a reclaimed lease.

No provider SDK, credentials, email/SMS/chat integration or live delivery endpoint is configured by this work package. Secrets must be injected by deployment configuration and must not be stored in the outbox. The event store and outbox are local SQLite persistence, not distributed queues or WORM storage.

## Production requirements remaining

- Select and configure an approved notifier/provider.
- Implement provider-specific authentication, idempotency and response mapping.
- Add delivery rate limits, provider quotas, dead-letter inspection and operator replay controls.
- Add external monitoring for outbox age, delivery failure rate and provider availability.
- Validate crash recovery and duplicate-send behavior in a deployed integration environment.
