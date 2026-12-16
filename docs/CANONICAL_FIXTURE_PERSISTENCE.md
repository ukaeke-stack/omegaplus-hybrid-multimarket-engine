# Canonical fixture persistence

## Scope

`FixtureStore` is the server-side persistence boundary for source observations used by Match Centre. It is separate from the historical completed-match v1 dataset contract: live and upcoming fixtures have no final score, and postponed/cancelled states must remain representable.

A provider-neutral `FixtureSourceAdapter` protocol and `import_registered_fixtures` orchestration function enforce the existing source registry: the source must be registered and enabled, and every record must carry the matching source ID and provider name. Normalized observations are written to an append-only SQLite store. This implementation does not connect to a football provider or create an HTTP endpoint; it is the controlled ingestion and persistence layer for a future approved provider and read API.

## Record contract

Each observation contains:
- Stable canonical fixture ID and UTC kickoff.
- Canonical competition ID/name/country and home/away team IDs/names.
- Season and an explicit lifecycle status.
- Provider source ID/name, provider record ID, content fingerprint and retrieval timestamp.
- A separate boolean verification assertion.
- Both full-time scores only when supplied; completed fixtures require both non-negative integer scores.

All timestamps are timezone-aware ISO-8601 and normalized to UTC. Matchday filtering converts kickoff to `Africa/Lagos` before comparing the calendar date.

## Trust and provenance

- `verified=True` is rejected unless the source ID is included in the operator-configured `trusted_source_ids` allowlist.
- Passing schema validation never marks a record verified.
- An identical source record/fingerprint/retrieval-timestamp retry is idempotent.
- Re-polling unchanged content with a later retrieval timestamp appends a new observation, preserving the retrieval history.
- Reusing the same source record ID and fingerprint with changed canonical content is rejected as a fingerprint collision; retrieval time is excluded from this content comparison.
- A changed fingerprint appends a new observation; prior observations remain queryable. Current reads select the latest snapshot for each provider source-record ID, so reschedules supersede old current state without deleting historical observations.
- Current-state reads select the newest snapshot per provider source-record ID, so reschedules replace that provider record's current state without deleting its prior history.
- Each batch is validated before a single SQLite transaction, so invalid batches write nothing.
- Database triggers prohibit update and delete of source observations.

## Conflict handling

Canonical identity is defined by competition ID, UTC kickoff, home-team ID and away-team ID. If multiple canonical fixture IDs claim the same competition/kickoff/home/away identity, the group is flagged as an identity conflict and omitted from normal reads. If multiple providers disagree on canonical fixture facts (kickoff, season, team/competition IDs, status or score) for the same fixture ID, that fixture is flagged as a source conflict and also omitted from normal reads. Separate diagnostic options expose either conflict class for reconciliation. Matching observations from multiple sources remain visible with their own provenance. The store does not silently merge provider IDs or choose a winning result.

## Remaining production gates

1. Select a real provider and approve its coverage, terms, rate limits and storage rights.
2. Implement its adapter against the fixture source contract; credentials stay in deployment secrets.
3. Configure the trusted source allowlist through reviewed deployment configuration.
4. Add an authenticated read/write service API and operational health/metrics.
5. Add provider-specific contract tests against real responses with credentials removed.
6. Add source-to-canonical identity mapping and human-reviewed reconciliation for collisions.
7. Deploy a managed database with backups and migration/restore procedures before production use.

No provider, credentials, fixtures or statistics are bundled in this change.


## Database lifecycle, schema guard and recovery (APP-38)

The persistent database wrapper performs a read-only `PRAGMA user_version`
preflight before constructing `FixtureStore`. A database declaring a version
newer than the application supports is rejected before the store can create
tables or indexes. Version 0 is treated as the existing APP-31 baseline and is
stamped version 1 after successful store initialization. This is a baseline
guard, not yet a general multi-version migration runner; future schema changes
must add ordered, individually tested migrations rather than increasing the
version constant without migration code.

`FixtureDatabase.backup_to(path)` requires an open database and uses SQLite's
online backup API, so committed WAL content is included in the snapshot. It
validates SQLite integrity and the supported schema version before publishing
the backup. Publication uses a same-filesystem hard link and refuses to
overwrite an existing destination.

`FixtureDatabase.restore_from(path)` requires the target database to be
closed. It validates the source, copies it to a temporary file in the target
directory, validates the copy, and atomically replaces the target only after
those checks pass. Existing target WAL/SHM sidecars block restore rather than
risking replay against replaced data. Corrupt or unsupported backups are
rejected without replacing the target.

These operations are local-filesystem safeguards. They are not a substitute
for scheduled off-host backups, retention policy, encryption at rest, backup
monitoring, disaster-recovery runbooks, or tested recovery on the eventual
production hosting platform.


The migration runner lives in `fixture_migrations.py`. It currently contains
only the APP-31 baseline migration; it does not yet alter application tables
beyond validating that baseline. Any future schema transition must be added as
a new numbered migration with forward-compatibility and rollback tests.
