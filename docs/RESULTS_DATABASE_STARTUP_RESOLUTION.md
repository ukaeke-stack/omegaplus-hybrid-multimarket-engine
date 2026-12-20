# Results database startup resolution

`resolve_results_database` is the fail-closed entry point for resolving the results SQLite path.
Call it before constructing any results worker, migration writer, scheduler integration,
or other object that opens the database writable.

## Explicit legacy upgrade mode

Existing installations that have not yet completed staged activation have no journal.
They must opt in explicitly:

- `OMEGAPLUS_RESULTS_DB_LEGACY_MODE=1` is the proposed deployment flag.
- The configured database must already exist and pass read-only SQLite integrity and
  foreign-key checks.
- The resolver does not create a journal or database.
- If the journal is absent and legacy mode is not explicitly enabled, startup fails.

This commit defines the resolver API and tests; it does not yet wire the proposed
environment flag into the results workers, combined acquisition worker, migration CLI,
or scheduler. Do not treat it as an end-to-end startup fence until those entry points
all call the resolver before opening writable connections.

## Journaled startup

When a journal exists, the resolver runs journal recovery first, checks that the
journal's active path exactly matches configured path, then performs read-only
SQLite integrity and foreign-key checks. A `prepared` journal blocks writable
startup: the activation/maintenance operation must be completed or rolled back first.
An `activated` state is a cutover that has not yet accepted runtime writes;
it remains eligible for rollback only while the candidate digest is unchanged.
The activation controller must call `finalize()` after cutover verification and
before allowing any worker to write. A `finalized` state verifies the durable
in-database generation/migration identity and SQLite integrity (including committed
WAL frames); it does not compare the mutable database file to its cutover digest.
A finalized database cannot be rolled back to the stale pre-activation backup.
`rolled_back` returns the verified prior database.

The resolver rejects symlink components and requires the active database and journal
to share a directory. Journal recovery can update the journal and atomically restore
the active file when recovering a verified interrupted transition; SQLite validation
itself uses read-only connections and does not checkpoint or mutate WAL state.

## Activation lifecycle safety

The activation journal now uses schema version 2 and embeds a stable activation
identity in the staged candidate before recording its immutable cutover digest.
After activation, the controller must explicitly finalize the cutover before
workers accept runtime writes. Finalized recovery checks the embedded generation
and migration identity, preserved-backup digest, and read-only SQLite integrity.
It supports committed WAL frames without checkpointing or mutating the database.

Rollback is deliberately limited to the pre-finalization `activated` state.
Once finalized, the preserved pre-activation backup is not a safe rollback target
because it does not contain subsequent runtime writes. A future rollback must use
a separately verified snapshot/restore or reconciliation procedure that preserves
post-cutover observations.

These changes are a low-level journal primitive only. Worker resolver integration,
maintenance ownership, authoritative supervisor exclusion and application-level
crash/race testing remain outstanding. Do not treat this branch as production-ready.

## Remaining integration gates

- Wire one canonical resolver into every results writer and worker before any
  writable SQLite connection is opened.
- Bind resolver startup to maintenance ownership and supervisor-attested process
  exclusion; a local path check is not proof that all writers are stopped.
- Ensure the migration CLI stages a sibling database and uses the activation journal
  only after maintenance and supervisor gates pass.
- Test concurrent starts and maintenance/activation races at the application boundary.
- Keep production migration, provider polling, collector activation and deployment
  disabled until all gates pass.