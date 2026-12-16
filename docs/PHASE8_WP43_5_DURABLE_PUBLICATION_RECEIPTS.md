# WP43.5 — durable publication receipts and audit-event ledger

## Implemented persistence primitive

Added `PublicationReceiptStore`, a SQLite-backed persistence component that:

- Persists a publication intent before an external publisher is called.
- Generates a stable receipt ID from the idempotency key.
- Fingerprints canonical JSON payloads with SHA-256.
- Returns the existing receipt for an identical idempotent retry.
- Rejects reuse of an idempotency key for a different payload.
- Appends one terminal delivery event (`submitted` or `failed`) and permits an identical retry of that event.
- Rejects conflicting terminal events, unknown receipts, invalid timestamps, and delivery events dated before the original intent.
- Enforces immutable intent rows and append-only event rows with SQLite triggers.
- Stores the intent and its initial `prepared` audit event in one database transaction.

The receipt status is derived from its event history; earlier events are not overwritten.

## Tests added

The new test module covers durable close/reopen recovery, identical retries, idempotency-key payload conflicts, terminal event idempotency, conflicting terminal outcomes, unknown receipts, invalid event types, timezone-aware timestamps, non-finite JSON rejection, chronological ordering, and database immutability triggers.

## Important delivery limitation

This is not an exactly-once external delivery guarantee. If an external publisher accepts a request but the process crashes before recording `submitted`, the local ledger cannot know whether delivery occurred. The caller must reconcile that ambiguous state with the external publisher before retrying. The ledger does not call a publisher or claim that an external receipt proves user-visible delivery.

## Production blockers

1. The serving API and authenticated publisher adapter do not yet exist in the verified repository state.
2. Actor identity and authorization are metadata inputs here, not authenticated identities; the production boundary must derive them from trusted authentication.
3. The SQLite file needs an operational durability, backup, restore, access-control, and concurrency policy before production use.
4. A transactional outbox/dispatcher and reconciliation procedure must be integrated with the real publisher.
5. The ledger must be wired to the security audit architecture and tested for database outage, process crash, retry, replay, and concurrent requests.
6. Automated test execution and CI evidence remain required before promotion.

## Safety boundary

The implementation is isolated to the feature branch and uses a local SQLite persistence abstraction in tests. No production database, API, credentials, deployment, betting execution, or user data was accessed or changed.
