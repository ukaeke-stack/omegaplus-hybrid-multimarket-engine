# Sport-scope schema migration audit

## Purpose

The sport-neutral identity contract must extend through persistent event, match, fixture, competition, participant, market and settlement records. A sport catalogue entry alone does not make those stores multi-sport safe.

The new read-only SQLite schema audit reports domain tables with an explicit sport_id, tables missing it, and tables that still hard-code a football default. It does not update schemas or assign sports to existing rows.

## Current code-level findings

- fixture_observations stores sport_id, but its schema defaults missing values to football. This is backward-compatible for current football ingestion but is not a safe default for a multi-sport ingestion boundary.
- match_observations is football-shaped and does not currently store sport_id.
- entity_mapping_decisions is sport-scoped and stores provider/canonical identity keys with explicit sport_id.
- Other stores must be inventoried against the actual deployment database; source-code inspection alone cannot prove a deployed schema is current.

## Migration rules

1. Run the audit against a read-only copy of each target database before planning migrations.
2. Do not assign a missing sport_id by guessing from team names, competitions, provider IDs or product defaults.
3. Backfill only rows whose sport can be proven from source records or explicit reviewer-approved evidence.
4. Preserve original row IDs, timestamps, source provenance and immutable observation history.
5. Introduce a required sport key at ingestion boundaries before enabling a second sport.
6. Keep unresolved rows quarantined and excluded from cross-sport forecasts and settlement.
7. Re-run the audit and compare its JSON artifact before and after each migration.

## Release gate

A second sport remains disabled until every in-scope persistent store has explicit sport scope, no unexplained legacy rows remain in the migrated scope, provider mapping and settlement contracts are tested, and chronological validation is independently satisfied.
