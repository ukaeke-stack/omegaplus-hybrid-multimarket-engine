# Sport-scope schema migration audit

## Purpose

The sport-neutral identity contract must extend through persistent event, match, fixture, competition, participant, market and settlement records. A sport catalogue entry alone does not make those stores multi-sport safe.

The read-only SQLite schema audit reports domain tables with explicit sport scope, tables missing it, football-default columns, nullable sport columns, null or blank identifiers, and non-empty identifiers absent from the registered sport catalogue. It does not update schemas or assign sports to existing rows.

## Current code-level findings

- `fixture_observations` stores `sport_id`, but its schema defaults missing values to football. This is backward-compatible for current football ingestion but is not a safe default for a multi-sport ingestion boundary.
- `match_observations` is football-shaped and does not currently store `sport_id`.
- `entity_mapping_decisions` is sport-scoped and stores provider/canonical identity keys with explicit `sport_id`.
- The audit flags nullable sport columns as incomplete even if their current rows happen to be populated. It counts null or blank identifiers and reports distinct unknown sport identifiers against the registered catalogue.
- Classification of domain tables uses table-name signals and therefore remains an inventory aid, not a complete semantic schema proof. Review its output against each target database.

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
