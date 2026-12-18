# WP64 — Stale snapshot and evaluation ordering protection

## Scope
Protect the durable incident lifecycle from delayed or out-of-order queue snapshots.

## Controls
- Persist a singleton evaluation watermark in the same SQLite database as alert transitions.
- Reject a snapshot whose generation timestamp is older than the latest accepted snapshot.
- Reject an evaluation timestamp earlier than the latest accepted evaluation.
- Compare and advance the watermark under the same SQLite write transaction as lifecycle transitions.
- Require a timezone-aware ISO-8601 snapshot generation timestamp at the workflow boundary.
- Equal snapshot timestamps remain allowed to support deterministic idempotent re-evaluation.

## Safety boundaries
Rejected evaluations make no alert lifecycle changes and do not advance the watermark. The watermark is ordering protection, not proof that the upstream snapshot is complete or trustworthy. It does not authorize provider polling, retry dispatch, approvals, feed/model activation, deployment, or wagering.

## Validation
Regression coverage verifies that a delayed empty snapshot cannot resolve a currently active incident. Existing incident lifecycle tests cover normal resolution, recurrence, recovery review, and idempotency.
