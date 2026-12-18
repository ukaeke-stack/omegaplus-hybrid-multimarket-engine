# Durable idempotent training handoff

The market discovery registry is an at-least-once producer. Its callback can be
accepted by a downstream worker and the producer can crash before marking the
queue item dispatched. A retry is therefore expected.

`SQLiteTrainingInbox` is a durable downstream acceptance adapter compatible
with the existing one-argument `training_dispatch(market)` callback. It derives
a stable versioned idempotency key from the canonical contract ID and commits
the accepted job, key, and canonical payload digest in one SQLite transaction.

Replay behavior:
- Same key, contract ID, and payload digest: return `False`; no second job.
- Same key with a different contract or payload: raise
  `TrainingHandoffConflict`; do not mutate the accepted job.
- New identity: persist one pending job and return `True`.

This closes the producer-acknowledgement crash window when this inbox is used as
the dispatcher. It does not make model training itself exactly-once. A worker
that claims and executes inbox jobs must still make its side effects idempotent
and record durable completion. SQLite here is a single-host durable inbox, not
a distributed queue or multi-host consensus system.
