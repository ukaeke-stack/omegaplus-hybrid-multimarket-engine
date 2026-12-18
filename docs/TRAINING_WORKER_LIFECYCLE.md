# Durable training worker lifecycle

`SQLiteTrainingInbox` records the accepted contract and canonical payload digest.
`SQLiteTrainingWorker` adds a separate execution lifecycle over the same
file-backed database.

## State transitions

- `pending -> processing`: a worker claims a job in `BEGIN IMMEDIATE`,
  increments its attempt count, and receives a random lease token and expiry.
- `processing -> completed`: only the current, unexpired lease owner/token
  can commit a durable completion receipt.
- `processing -> pending`: a retryable failure is recorded with a compact
  sanitized failure code, unless the attempt limit has been reached.
- `processing -> dead_letter`: permanent failures and exhausted attempts
  are retained for operator review.
- An expired lease can be reclaimed. A previous worker's token cannot complete
  or fail the reclaimed job.

Every claim, retry, completion, and dead-letter transition appends an audit event.
SQLite triggers prevent ordinary event updates/deletes. This remains a
single-host queue; the journal is not tamper-proof against database-file or DDL
compromise and is not a distributed queue.

## Execution contract

Claims are at-least-once. A worker can perform an external training side effect
and crash before recording completion. Training execution must therefore use
the stable `idempotency_key` as its own idempotency identity, or write its
result and completion receipt in one transaction when both share a database.
The inbox does not claim exactly-once model training.

Failure codes must be short, sanitized identifiers. Provider payloads, secrets,
exception text, and user data must not be copied into the audit journal.
