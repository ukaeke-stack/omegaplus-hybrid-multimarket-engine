# Results Page Store: Canonical Consumer Compatibility Contract

## Decision

The transactional results database must become the canonical completed-results database consumed by existing readers. It must not remain an isolated parallel observation store.

The migration target is one dedicated, file-backed SQLite database (the future `OMEGAPLUS_MATCH_DB` path) containing:

- `results_page_cursor`, `results_page_receipts`, `results_page_observations`,
  `results_page_events`, `results_page_lease`, and migration metadata;
- the existing canonical `match_observations` table and its append-only protections;
- losslessly imported legacy observations in `match_observations`, retaining their
  original observation IDs, fingerprints, timestamps, provenance and values.

The old scheduler database remains separate. Its statistics-provider polling,
statistics state and leases are not moved or rewritten. The results worker stops
using the legacy results cursor and results polling lease only after the new database
has been migrated, verified and explicitly activated.

## Why this boundary is required

Existing downstream readers use `CanonicalMatchStore` and its
`all_observations()`, `observations_for_match()` and
`observation_count()` methods. The statistics backfill worker and fixture
statistics CLI discover completed fixtures through `all_observations()`.
The results quality audit also expects the canonical observation field names,
including `match_id` and `observation_fingerprint`.

A separate `results_page_observations` table alone is therefore not compatible.
Writing the page store first and the old match database second is also unsafe:
a process crash between those commits recreates the original two-database
consistency gap.

## Atomic compatibility projection

Extend `ResultsPageStore` so that a successful page commit writes both:

1. the normalized page receipt and its market/research-oriented result observation;
2. the canonical `match_observations` projection used by existing readers.

Both writes, the append-only page event, and cursor advancement must occur inside
the same `BEGIN IMMEDIATE` transaction in the same SQLite file. The lease token,
monotonic generation and expiry must be checked inside that transaction.

The canonical projection must preserve the existing `CanonicalMatchStore`
contract:

- canonical columns: `match_id`, `kickoff_utc`, `competition`, `home_team`,
  `away_team`, `home_goals`, `away_goals`, `source`,
  `retrieved_at_utc`, `observation_fingerprint`, `inserted_at_utc`;
- canonical fingerprint algorithm must match the current implementation exactly,
  including `retrieved_at_utc`;
- no coercion of identifiers, scores or timestamps;
- append-only update/delete protections remain in force.

Projection rules:

- Insert a canonical observation only when a new normalized result observation is
  inserted. A repeated unchanged result on another page receipt must not create a
  second canonical row merely because its retrieval timestamp differs.
- A changed score or other changed normalized result content creates a new
  normalized observation and a new canonical observation, preserving correction
  history.
- An identical page replay creates no new observation in either table.
- Keep source/provenance and retrieval timestamps from the actual accepted fetch.
- Never replace or silently rewrite a prior canonical row.

The canonical projection is a compatibility/read model, not an independent
persistence step. It must not use `CanonicalMatchStore.record_observation()`
after the page transaction.

## Migration requirements

The migration must populate the canonical `match_observations` table from the
legacy match snapshot without recomputing fingerprints or changing values.
Preserve observation IDs where feasible and verify exact row-level equality,
including original `inserted_at_utc`. Retain the current lossless archive and
manifest as an additional forensic copy; the archive is not a substitute for the
active canonical read table.

The destination schema must be checked against the exact supported canonical DDL,
including its unique fingerprint constraint, non-negative score checks, index and
append-only triggers. Reject unsupported or partially migrated destination state.

Migration verification must independently compare source and destination canonical
rows, row counts, fingerprints and deterministic digests. The old match and
scheduler source files remain untouched and available for rollback.

## Runtime wiring and cutover

- Configure the new unified results database as `OMEGAPLUS_MATCH_DB` for both the
  results page store and existing canonical readers.
- Keep `OMEGAPLUS_SCHEDULER_DB` pointing at the existing scheduler database for
  the statistics worker's provider polling and statistics state.
- Do not change the statistics worker's polling namespace or statistics database.
- Keep the legacy results worker behind its existing disabled-by-default control
  until migration, consumer compatibility, crash recovery, concurrency/fencing,
  rollback and exact-head CI gates pass.
- Use one worker replica for the SQLite-backed lease and persistent volume.
- Do not activate providers or deploy/cut over as part of this code change.

## Required tests

1. New result page commit atomically creates both normalized and canonical rows.
2. Injected failure before cursor advancement rolls back receipt, both observation
   tables, event and cursor together.
3. Identical page replay and identical result on a different receipt do not add
   canonical duplicates.
4. A corrected result appends a new canonical row and remains visible to existing
   `CanonicalMatchStore` readers.
5. Existing statistics-worker candidate discovery and fixture-statistics CLI can
   read migrated and newly ingested results through the unchanged canonical API.
6. Legacy migration preserves exact canonical rows and original fingerprints.
7. A stale lease generation cannot write either observation table or move cursor.
8. Statistics scheduler tables and state remain unchanged by results migration and
   cutover.
9. Crash/restart tests cover before commit, during transaction, after commit before
   acknowledgement, and recovery/replay.
10. Staged activation and rollback tests prove that interrupted migration never
    destroys the legacy source or exposes a partially verified target.
