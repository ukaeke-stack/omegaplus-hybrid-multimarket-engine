# WP43.6 — transactional outbox and delivery reconciliation

## Implemented testable primitive

Added `TransactionalOutbox` as an isolated SQLite-backed delivery queue.

- `enqueue` writes the immutable payload snapshot and pending outbox row in one SQLite transaction.
- Idempotency keys return the same item for an identical payload and reject a different payload.
- `claim` atomically leases the oldest ready item using `BEGIN IMMEDIATE`; only one concurrent worker can claim a given ready item.
- Leases carry an owner, opaque token, and expiry. Expired leases can be reclaimed; the former worker cannot acknowledge or reschedule using its stale token.
- `acknowledge` requires the active, unexpired lease and a non-empty external receipt.
- `retry_or_dead_letter` applies a caller-supplied delay and attempt ceiling. Exhausted items move to `dead_letter`.
- Outbox events are append-only and include queued, claimed, expired, retry-scheduled, delivered, and dead-letter transitions.

## State model

```text
pending --claim--> leased --acknowledge--> delivered
   ^                  |
   |                  +--failure below attempt limit--> pending (delayed)
   |                  |
   +--lease expiry----+
                      +--failure at attempt limit--> dead_letter
```

## Crash and ambiguity handling

1. Crash before enqueue commit: neither payload nor queue item exists.
2. Crash after enqueue commit but before claim: item remains pending and is eligible for a worker.
3. Crash after claim but before external send: lease expires; another worker can reclaim it.
4. External send succeeds but worker crashes before acknowledge: delivery is ambiguous. The next worker must query/reconcile the external publisher using the stable item/idempotency identity before sending again. Blind resend is unsafe.
5. External send fails before acceptance: worker records a retry with delay; after the attempt ceiling, the item enters dead-letter for human review.
6. A stale worker cannot acknowledge or schedule retry after lease expiry or reclamation.

## Integration boundary and remaining blockers

This outbox is currently a standalone persistence primitive; it is not yet wired into `PublicationReceiptStore`, a serving API, or a real publisher. It does not itself guarantee exactly-once external delivery. Before production use:

- Use one authoritative transaction boundary for forecast publication intent, receipt, audit event, and outbox row.
- Define publisher-side idempotency/reconciliation by stable item ID; if the publisher cannot query or deduplicate, exactly-once effects cannot be promised.
- Derive worker identity from authenticated service credentials, not caller-supplied strings.
- Configure SQLite or a production database with supported locking, backup, restore, file permissions, retention, and operational monitoring.
- Define lease duration, retry backoff/jitter, maximum attempts, dead-letter alerting, and manual replay authorization.
- Add integration tests against the actual publisher for success, timeout-after-acceptance, duplicate delivery, process crash, database outage, and replay.
- Keep external side effects outside the database transaction; never hold a database write lock while making network calls.

## Tests added

The test module covers atomic enqueue persistence and reopen, idempotency, concurrent claim exclusion, lease expiry/reclamation, stale-token rejection, successful acknowledgement, delayed retry, dead-letter transition, invalid timestamps/payloads, and append-only event enforcement.

## Safety boundary

Only the feature branch and test code were changed. No production API, database, credentials, deployment, betting execution, or user data was accessed or changed. This increment does not enable forecast serving.
