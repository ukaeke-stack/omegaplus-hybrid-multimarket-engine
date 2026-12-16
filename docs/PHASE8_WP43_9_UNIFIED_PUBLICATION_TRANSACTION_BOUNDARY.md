# WP43.9 — Unified publication transaction boundary

## Status
Design and acceptance contract only. The current receipt ledger and transactional outbox are separate SQLite connections and independently committed stores. The reconciliation helper detects divergence; it does not provide atomicity. This document does not claim that they have been unified.

## Required architecture
A production publication intent must create, in one database transaction:
1. the immutable publication intent and stable idempotency key;
2. the outbox delivery row;
3. the initial audit event;
4. the payload fingerprint and schema/version metadata.

The transaction must commit all four records or none. The outbox worker must claim and update delivery state in that same database. Receipt status should be derived from the authoritative event history or maintained by a transactionally consistent projection.

## Invariants
- One idempotency key identifies exactly one canonical payload and one publication intent.
- A conflicting payload for an existing key is rejected without writes.
- Intent, outbox row, and initial audit event are inserted atomically.
- Every state transition and its audit event commit atomically.
- Audit history is append-only; operational projections may change only inside the same transaction that appends the corresponding event.
- Lease claims use compare-and-set semantics and fresh unguessable lease tokens.
- A worker may acknowledge only with its current, unexpired token.
- External delivery is at-least-once unless the external publisher supports durable idempotency using the same stable key.
- An ambiguous timeout is not treated as failure or success. The worker records an unknown/ambiguous outcome and reconciles against the publisher before retrying.
- Reconciliation never silently repairs conflicting payloads or terminal outcomes.

## Migration sequence
1. Introduce one PublicationStore owning one SQLite connection and schema for intents, outbox items, and audit events.
2. Implement prepare_and_enqueue() using BEGIN IMMEDIATE; validate idempotency and payload before inserting all records.
3. Move claim, acknowledge, retry, dead-letter, and receipt queries onto that store. Each transition plus audit append is one transaction.
4. Add an explicit ambiguous outcome and reconciliation workflow; do not auto-retry ambiguous remote acceptance.
5. Provide a read-only compatibility adapter for existing receipt/outbox interfaces during migration.
6. Add a migration/import utility that verifies keys, payload hashes, IDs, event order, and terminal-state consistency before importing. Quarantine mismatches; never guess or auto-repair.
7. Remove the dual-store path only after compatibility, migration, concurrency, restart, and failure-injection tests pass.

## Acceptance tests
- Inject failure after each insert in prepare_and_enqueue(); verify no partial rows remain.
- Concurrently prepare the same key and payload; exactly one intent/outbox pair exists and callers receive the same identity.
- Concurrently prepare the same key with different payloads; one succeeds and the other receives a conflict.
- Inject failure during each state transition's audit append; neither state nor audit event is partially committed.
- Reopen the database after each transition and verify the event history and state projection.
- Expire and reclaim a lease; the previous token cannot acknowledge or reschedule.
- Simulate remote acceptance followed by client timeout; state becomes ambiguous and is not blindly resent without external idempotency/reconciliation.
- Import matching legacy records successfully; quarantine missing, mismatched, or contradictory records with a report.
- Verify integrity constraints and append-only triggers under direct SQL attempts.

## Security and operational blockers
The existing stores do not authenticate actor or worker identities. SQLite triggers are not tamper-proof against a database owner. Production use additionally requires authenticated authorization, durable backups, restore drills, encryption/access controls appropriate to deployment, monitoring, retention policy, and a reviewed publisher integration. No production endpoint or deployment is authorized by this design.
