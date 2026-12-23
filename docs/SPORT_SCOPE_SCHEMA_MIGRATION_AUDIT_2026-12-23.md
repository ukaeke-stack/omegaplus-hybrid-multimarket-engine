# Sport-scope schema migration audit

## Purpose

The sport-neutral identity contract must extend through persistent event, match, fixture, competition, participant, market and settlement records. A sport catalogue entry alone does not make those stores multi-sport safe.

The read-only SQLite schema audit reports domain tables with explicit sport scope, tables missing it, football-default columns, nullable sport columns, null or blank identifiers, and non-empty identifiers absent from the registered sport catalogue. It does not update schemas or assign sports to existing rows.

## Current code-level findings

- `fixture_observations` stores nullable `sport_id` without a football default. New writes require an explicit registered sport; historical rows from pre-scope databases remain NULL and unresolved. The football-specific API-Football adapter explicitly sets `sport_id="football"`.
- `match_observations` previously lacked `sport_id`; the compatibility migration now adds a nullable column and leaves all historical rows unresolved (NULL).
- `entity_mapping_decisions` is sport-scoped and stores provider/canonical identity keys with explicit `sport_id`.
- The audit flags nullable sport columns as incomplete even if their current rows happen to be populated. It counts null or blank identifiers and reports distinct unknown sport identifiers against the registered catalogue.
- Classification of domain tables uses table-name signals and therefore remains an inventory aid, not a complete semantic schema proof. Review its output against each target database.

## Canonical match storage change

The canonical match ingestion path now carries an optional `sport_id` field and validates supplied values against the registered sport catalogue. CSV ingestion accepts an explicit `sport_id` column without requiring it for historical source files that predate the field. Provider match IDs are deduplicated within a sport namespace rather than globally.

The append-only `match_observations` store adds a nullable `sport_id` column for compatibility with existing databases. Existing rows remain NULL and are not reclassified. New persisted observations require a registered explicit sport ID. Existing unscoped observation fingerprints remain readable and idempotently reusable, but cannot be used to insert new unscoped observations. Reads expose the sport ID and can filter by it.

This is a compatibility migration, not a declaration that the table has passed the strict multi-sport release gate: its nullable column and unresolved historical rows remain visible to the audit. No existing match is automatically labelled football.

## Fixture observation identity and quality audit

Fixture observation fingerprints include the explicit sport identifier. The store exposes a sport-aware lookup and a composite `(sport_id, fixture_id, retrieved_at_utc)` index so repeated provider IDs are isolated by sport. The read-only fixture quality audit now groups observations by `(sport_id, fixture_id)`, preventing kickoff or team/competition corrections in one sport from being misreported as conflicts in another sport. Historical NULL-scope fixture observations form their own unresolved namespace and are not merged with scoped records.

## Migration rules

1. Run the audit against a read-only copy of each target database before planning migrations.
2. Do not assign a missing sport_id by guessing from team names, competitions, provider IDs or product defaults.
3. Backfill only rows whose sport can be proven from source records or explicit reviewer-approved evidence.
4. Preserve original row IDs, timestamps, source provenance and immutable observation history.
5. Introduce a required sport key at ingestion boundaries before enabling a second sport.
6. Keep unresolved rows quarantined and excluded from cross-sport forecasts and settlement.
7. Re-run the audit and compare its JSON artifact before and after each migration.
8. Use `--strict` to fail the audit command when domain tables are legacy-unscoped, have nullable, null/blank, or unknown sport scope, or retain a football-only default. A football default is not an explicit multi-sport ingestion contract. The catalogue check establishes identifier recognition only; planned sports are not thereby operational.

## Release gate

A second sport remains disabled until every in-scope persistent store has explicit non-null sport scope, no unexplained legacy, unresolved, or unknown-sport rows remain in the migrated scope, provider mapping and settlement contracts are tested, and chronological validation is independently satisfied.
