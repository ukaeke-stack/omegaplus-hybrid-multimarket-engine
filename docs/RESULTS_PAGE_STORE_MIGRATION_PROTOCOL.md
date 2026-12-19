# Results Backfill Store Migration Protocol

## Status

Design contract for the migration from the legacy completed-results worker stores to
`ResultsPageStore`. This document does not authorize or perform a migration. The
legacy worker remains the active implementation until the migration code, worker
integration, recovery tests, and exact-head CI are complete.

## Source databases and ownership

The legacy results pipeline uses two SQLite files:

1. Match database (`OMEGAPLUS_MATCH_DB`): `match_observations` is the canonical,
   append-only score-observation table. Its unique identity is the stored
   `observation_fingerprint`, which includes `retrieved_at_utc`.
2. Scheduler database (`OMEGAPLUS_SCHEDULER_DB`): results cursor and page events
   are `results_backfill_cursor` and `results_backfill_events`. The same file
   also contains provider polling state/events used by the statistics collector.

The migration must copy only results-specific scheduler state. It must not change,
move, rename, delete, or reinterpret statistics collector state or its lease
namespace.

## Safety invariants

- Migration is explicit and disabled by default. It never runs implicitly when a
  worker starts.
- Source files are never modified or deleted. A migration operates on verified,
  read-only snapshots/copies and preserves originals for rollback.
- Validate exact expected source tables, columns, indexes, triggers, SQLite
  integrity, and schema shape before copying. Unknown or partially migrated
  schemas fail closed.
- Record source file identity, schema fingerprint, row counts, and deterministic
  content digests. Recheck the source snapshot before completion.
- Copy all observations with their original values, including original
  `observation_fingerprint`, retrieval time, source, and inserted timestamp.
  Do not recompute legacy fingerprints using the new store's identity rule.
- Preserve conflicting observations as separate evidence. Never silently deduplicate
  rows by fixture ID or score.
- Copy cursor state and append-only results page events without fabricating
  receipts. Legacy events are not provider payload receipts and must remain
  explicitly identified as imported legacy audit records.
- Do not import a live provider lease as active. The new store must issue a fresh,
  monotonically increasing lease generation after migration.
- Keep the migration idempotent. A retry with the same migration ID and identical
  source digests must verify and return the completed result; changed source
  digests or partially applied state must fail closed pending reconciliation.
- Migration completion is recorded only after destination row counts, digests,
  cursor state, and foreign-key/integrity checks pass.
- Never claim cross-file atomicity. The two legacy files cannot be atomically
  committed together with a normal SQLite transaction.

## Controlled migration phases

1. **Preflight** — resolve explicit source and destination paths; reject identical
   paths, missing files, in-memory DBs, symlinks/ambiguous paths, active WAL
   writers, and unsupported schema versions. Acquire a migration lock.
2. **Snapshot** — use SQLite's backup API to create consistent read-only snapshots
   of both source databases. Run `PRAGMA integrity_check` and compute deterministic
   logical digests over the exact tables to be migrated.
3. **Validate** — compare the source schema to the documented expected schema;
   validate every row's types, required fields, timestamps, counts, and uniqueness.
   No lossy coercion is allowed.
4. **Stage** — copy data into a temporary destination database using bounded
   batches and one destination transaction. Include a manifest with source
   digests, schema fingerprints, row counts, migration version, and status.
5. **Verify** — independently re-read staged data and compare exact row-level
   content and aggregate digests. Confirm cursor invariants and append-only audit
   history. Confirm that no active results lease was imported.
6. **Activate** — only after verification, atomically promote the staged database
   file while the worker is stopped and no destination connection is open. Keep
   a recoverable prior destination backup.
7. **Complete** — write a completion manifest and permit the new worker to claim a
   fresh lease. A crash before activation leaves the old worker and sources
   untouched; a crash after activation but before acknowledgement is recovered
   by verifying the manifest and destination digest, not by repeating a blind copy.

## Required migration tests

- Empty and populated source databases.
- Exact preservation of duplicate-score observations that differ by source or
  retrieval timestamp.
- Conflicting schema, missing column, unexpected trigger/index, malformed row,
  invalid timestamp, and corrupted source rejection.
- Snapshot consistency while a source writer is active.
- Source mutation after snapshot and before completion.
- Crash at every phase, including after destination commit and before activation.
- Retry with same migration ID and digests; rejection with changed digests.
- Partial staging cleanup without touching original sources.
- Cursor and event preservation, including completed and in-progress cursors.
- No migration of live results lease; fresh generation required after activation.
- Statistics worker tables and provider polling records remain byte-for-byte
  unchanged in the source scheduler database.
- End-to-end worker recovery after activation, including replay after commit before
  acknowledgement and stale-worker fencing.

## Worker cutover gate

Do not wire the worker to the new store or remove legacy results cursor/lease use
until migration is verified and the following all pass on the exact PR head:
unit tests, migration tests, worker integration tests, crash/restart tests,
concurrency/fencing tests, full Python CI, and independent review of migration
rollback behavior. The statistics collector must remain on its existing database
and lease path unless a separately reviewed change proves compatibility.
