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
`activated` and `rolled_back` states return the verified active path and journal
generation/migration identity.

The resolver rejects symlink components and requires the active database and journal
to share a directory. Journal recovery can update the journal and atomically restore
the active file when recovering a verified interrupted transition; SQLite validation
itself uses read-only connections and does not checkpoint or mutate WAL state.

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