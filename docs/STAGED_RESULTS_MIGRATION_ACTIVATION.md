# Staged Results Migration Activation and Recovery Contract

## Status

Implementation contract for Issue #708. This document is a design gate, not evidence that activation or rollback has been implemented. No production migration or worker cutover is authorized by this document.

## Required path layout

All files must reside on the same persistent filesystem so that same-filesystem atomic rename semantics are available.

- `results.sqlite`: active database path resolved by workers.
- `results.sqlite.staging.<migration-id>`: isolated candidate database.
- `results.sqlite.backup.<activation-id>`: preserved prior active database.
- `results.sqlite.activation.json`: small activation journal, written atomically through a temporary sibling file, fsync, rename, and parent-directory fsync.
- `results.sqlite.maintenance`: exclusive maintenance ownership record.

Never overwrite or delete the only known-good active database or source evidence.

## Worker exclusion protocol

The current implementation adds a shared-scheduler-database maintenance handshake for cooperating worker versions:

1. A worker atomically registers a cycle in `provider_poll_worker_cycles` before it initializes or claims provider work. The same SQLite transaction checks for an existing maintenance request. A maintenance request and a new worker cycle therefore cannot both win.
2. The migration owner calls `request_maintenance`, which inserts a unique token in `provider_poll_maintenance`. This immediately blocks new provider claims and new cooperating worker cycles, even while current cycles drain.
3. A worker already in a cycle is allowed to finish its current fetch/persistence path. Its wrapper closes the stores and releases/abandons provider leases according to the existing worker logic before calling `end_worker_cycle`.
4. `end_worker_cycle` deletes only the exact cycle token and appends an acknowledgement for the exact maintenance token that was current at that moment.
5. The migration owner polls `maintenance_readiness`. It may proceed only when no worker cycles and no unexpired provider leases remain. A stale token, missing cycle token, or unresponsive worker fails closed. There is no automatic timeout cleanup of active cycles.
6. The maintenance token must remain held throughout staging, verification, activation, and reconciliation. Workers refuse new cycles until the owner explicitly releases it.

The handshake is a coordination mechanism for workers running this protocol; it is not yet proof that every process capable of writing the legacy database is cooperating. A pre-upgrade or uncooperative worker can be invisible to the cycle table. Before migration, the supervisor must independently stop or upgrade every configured worker instance and verify the single-replica deployment state. Unknown or unverified worker processes must block migration. Do not treat a PID, an expired provider lease, or an empty cycle table alone as proof that an uncooperative process is dead.

This increment does not yet implement a worker-instance registration/heartbeat inventory, supervisor attestation, staging database, activation journal, crash recovery, or rollback. It must not be used as authorization to migrate production data.

## Staging protocol

1. Validate canonical source paths, reject symlinks and path aliases, and ensure source, scheduler, staging, active, and backup paths are distinct.
2. Acquire maintenance ownership and prove worker quiescence.
3. Checkpoint source WAL files using a controlled writable maintenance connection only after workers are quiescent. Preserve source files; do not delete WAL/SHM files by hand.
4. Create consistent SQLite backup snapshots. Run integrity checks and deterministic logical digests over all migrated tables.
5. Build the candidate at a unique sibling staging path. Keep the candidate inaccessible to normal workers.
6. Copy canonical observations losslessly, preserve legacy audit rows as explicitly typed archive evidence, and restore only results-owned cursor state. Do not fabricate new provider page receipts from legacy events.
7. Run schema contract checks, foreign-key checks, integrity checks, exact row-level comparisons, digest comparisons, cursor checks, and statistics-consumer compatibility checks.
8. Close every candidate connection, checkpoint its WAL, verify no uncheckpointed frames remain, and fsync the candidate file and containing directory.
9. Write a `verified` manifest containing migration ID, source digests, schema versions, row counts, candidate digest, verification version, and timestamp. A migration is not activated merely because this manifest exists.

## Activation journal and atomic cutover

The journal is the recovery authority. It must contain a monotonically increasing activation generation, migration ID, prior active file identity/digest, candidate file identity/digest, and one of these states:

- `prepared`: candidate verified; active path unchanged.
- `backup_preserved`: prior active database preserved and verified.
- `candidate_promoted`: candidate atomically renamed to active path; directory fsynced.
- `activated`: active path re-opened read-only and its digest/schema verified; journal committed.
- `rolled_back`: prior active database restored and verified.
- `recovery_required`: state is ambiguous; workers must remain stopped.

For a first deployment with no prior active file, the journal must explicitly record `prior_active=null`; do not infer this from a missing file during recovery.

Use same-filesystem atomic rename operations and fsync the parent directory after each journal or database rename. Do not claim a multi-file transaction: the journal plus database rename is a recoverable protocol, not one atomic SQLite transaction.

Workers resolve the active path only after validating the journal. They must refuse startup for malformed, unknown-version, or ambiguous journal states. A worker must not silently fall back to the legacy path.

## Crash recovery rules

- Before `prepared`: discard only incomplete staging artifacts after verifying they are not referenced by a journal; preserve source and active files.
- `prepared`: active path remains authoritative; staging can be verified and activation retried or explicitly abandoned.
- `backup_preserved`: active path remains old; verify backup and candidate before continuing.
- `candidate_promoted`: inspect active candidate digest and preserved backup; either complete activation or restore backup. Never guess.
- `activated`: verify active candidate digest before workers resume.
- Any mismatch, missing referenced file, digest conflict, or unsupported journal state transitions to `recovery_required`; workers remain stopped pending operator review.
- Rollback is a new journaled activation generation. Preserve the failed candidate for forensics; do not delete it automatically.

## Completion semantics

Migration status must be represented as separate states: `staged`, `verified`, `activated`, and `rolled_back`. Do not write a generic completed marker before post-stage verification. A failed verification must leave the candidate unactivated and explicitly failed/quarantined; retry must reconcile the same migration ID and exact source/candidate digests.

Legacy results page events remain losslessly archived with their original schema and row values. They are not new page receipts and must not be counted as `results_page_events` unless a separately reviewed, semantics-preserving mapping is proven.

## Mandatory tests

- Maintenance request blocks new work; worker acknowledges only after transaction completion and connection closure.
- Migration refuses to proceed if any worker is unresponsive, has an active lease, or reports an unknown host.
- Concurrent worker startup and migration acquisition cannot both succeed.
- WAL checkpoint and snapshot tests with a deliberately active writer.
- Fault injection after every staging, fsync, journal write, rename, verification, and acknowledgement boundary.
- Restart recovery for every journal state, including malformed journal and missing backup/candidate files.
- Rollback restores byte/digest-verified prior active DB and preserves failed candidate.
- First activation with no prior active DB is explicit and recoverable.
- Statistics tables and polling state remain unchanged.
- No production provider call is needed for any of these tests.

## Release gate

Do not merge PR #704, enable transactional mode, migrate production files, enable collectors, or deploy the worker until implementation, exact-head CI, crash/restart tests, concurrency tests, independent review, and data-readiness evidence all pass.
