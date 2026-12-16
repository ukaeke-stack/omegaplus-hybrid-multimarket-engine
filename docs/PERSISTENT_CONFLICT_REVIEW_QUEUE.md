# Persistent Conflict Review Queue

## Purpose
Persist cross-provider disagreement findings as reviewable cases without deciding which provider is authoritative.

## Lifecycle
- New deterministic finding: `pending`.
- Reviewer may move pending to investigating or escalated.
- Investigating may return to pending, resolve, or escalate.
- Escalated may return to investigating or resolve.
- Resolved is terminal in this version; a materially new observation produces a new finding fingerprint/case.

Every review transition requires a non-empty reviewer identity, evidence reference and rationale. Resolution therefore cannot be recorded as an un-attributed status flip.

## Immutability and idempotency
- The conflict snapshot is immutable and content-addressed by SHA-256.
- Re-recording the same snapshot is idempotent and does not create a duplicate event.
- Review decisions are append-only; current status is derived from the latest event.
- Database triggers reject update/delete of snapshots and review events.

## Blocking semantics
Only `resolved` is non-blocking. Pending, investigating and escalated findings remain blocking. Consumers must explicitly query the queue and must not treat a conflicted result as verified merely because a detector returned a finding or one source appears more plausible.

## Boundaries
This is a local SQLite review ledger, not a multi-user authorization system. Reviewer strings and evidence references are recorded but not authenticated or dereferenced. It does not rank sources, grant data rights, establish training/commercial permission, settle predictions, or deploy services. Production use still requires authenticated identities, evidence retention/access controls, backup/restore, operational monitoring and a defined review SLA.
