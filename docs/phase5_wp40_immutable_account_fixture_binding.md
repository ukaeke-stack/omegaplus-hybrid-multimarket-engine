# Phase 5 WP40 — Immutable account-to-fixture binding

## Implemented

The account publication ledger now stores a separate
`account_forecast_fixture_bindings` relation. Each binding is keyed by
`(account_id, forecast_id)` and records:

- canonical match ID;
- competition identity;
- home and away team orientation;
- kickoff timestamp normalized to UTC;
- mapping provenance and reviewer identity;
- binding timestamp and deterministic SHA-256 fingerprint.

The composite foreign key prevents a binding from referencing a forecast
owned by another account. The write path requires the forecast to exist and
rejects a binding timestamp earlier than publication. Exact retries are
idempotent; conflicting retries are rejected. SQLite triggers prevent update
and delete operations. Reads always require both account and forecast IDs.

## Trust boundary

This is an immutable record of a reviewed fixture mapping, not proof that the
reviewer is authorized or that the provider's fixture identity is correct.
The caller must obtain `reviewed_by` and `mapping_provenance` from a trusted
review workflow. This implementation does not infer fixture identity from
team names or a shared match ID, and it does not enable account settlement
verification.

## Migration / deployment notes

The table is created with `CREATE TABLE IF NOT EXISTS` when the ledger opens.
Existing publication rows are not backfilled automatically: there is no safe
basis for silently assigning canonical fixtures to old forecasts. Legacy
forecasts remain unbound until a reviewed mapping is explicitly recorded.
Production deployment still requires migration review, authorization around
the reviewer identity, and integration with the authenticated result verifier.

Over 2.5 remains the only supported publication market.
