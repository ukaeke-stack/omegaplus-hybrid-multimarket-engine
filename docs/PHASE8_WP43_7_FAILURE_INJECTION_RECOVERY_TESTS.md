# WP43.7 — failure-injection and end-to-end recovery tests

## Scope

This increment adds a test-only recovery harness for the SQLite transactional
outbox. All databases are temporary test databases. The fake publisher is not
a production adapter and is deliberately explicit about its idempotency
assumption.

## Failure scenarios covered

1. Process restart after enqueue commit: the pending item and queued event
   survive reopening the database.
2. Worker termination after claim but before network delivery: the lease
   remains until expiry, then a second worker reclaims the same item with a
   different token.
3. Ambiguous remote acceptance: a simulated publisher accepts a request, the
   worker terminates before local acknowledgement, and recovery retries using
   the same stable item ID. The fake publisher deduplicates that identity and
   returns the original receipt.
4. Audit-event insert failure during enqueue: the transaction rolls back the
   outbox item, preventing an item without its initial event.
5. Audit-event insert failure during claim: the lease and attempt increment
   roll back, leaving the item pending.

## Guarantees and limits

The ambiguous-delivery test proves only that a publisher which honors a stable
idempotency key can suppress duplicate effects in this simulated scenario.
It does not prove exactly-once delivery, remote reconciliation, or behavior of
any real publisher. Without remote idempotency or a queryable reconciliation
API, a timeout after remote acceptance remains ambiguous and must not be
blindly retried.

The tests do not establish filesystem durability under power loss, backup and
restore, production database availability, authenticated worker identity,
retention policy, operational alerting, or serving integration. Those remain
release blockers. No production service, database, credentials, deployment,
betting execution, or user data is touched.
