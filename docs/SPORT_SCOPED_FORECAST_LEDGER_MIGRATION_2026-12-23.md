# Sport-scoped forecast and settlement ledger migration

## Status

This document defines the persistence boundary for sport-scoped forecasts and settlements. The additive nullable-column migration and a read-only unresolved/unknown-scope audit are now implemented in `AccountScopedForecastLedger`; explicit sport-required writes and database-enforced cross-table consistency remain unfinished.

## Existing boundary

The account forecast ledger currently scopes forecast identifiers by account and stores a market identifier, candidate identifier, publication timestamp and immutable payload. Fixture bindings and verified settlements are also account-scoped. Account isolation is not sport isolation: the schema does not independently identify the sport for a forecast, fixture binding or settlement.

The current prediction request and prediction value contracts identify a match and market but do not carry a sport identifier. The market catalogue is shared and does not establish that every market is supported by every sport.

## Implemented migration increment

- Added nullable `sport_id` columns to published forecasts, fixture bindings and verified settlements to preserve historical rows; new forecast, binding and settlement writes now require explicit registered sport identity.
- Existing records are preserved with `sport_id = NULL`; no football inference or payload rewrite occurs.
- Added a local registered-sports catalogue table, account/sport/forecast lookup indexes and database triggers rejecting unregistered forecast scope, missing/mismatched fixture-binding scope and missing/mismatched settlement scope. The read-only audit reports unresolved/unknown historical identities and cross-table mismatches.
- Result-source reconciliation now requires every authenticated result to carry the same registered sport identity and preserves that identity in its canonical consensus record and fingerprint.
- Added regression coverage for opening a pre-migration database, preserving legacy payloads and unique identities, allowing same-account forecast-ID reuse across sports, checking foreign-key integrity, sport-aware pagination, rejecting cross-sport fixture bindings/settlements and rejecting missing or mixed sport identities in result consensus.
- The legacy primary key remains account + forecast ID in this increment. It therefore does not yet permit the same forecast ID to be reused by one account across different sports.
- New write APIs require registered sport identity and database triggers enforce matching scope for forecasts, bindings and settlements. The legacy primary key remains account + forecast ID, so same-account cross-sport forecast-ID reuse is not yet supported. This remains a preparatory increment, not a multi-sport publication release gate.

## Required target contract

1. Add an explicit `sport_id` to prediction requests, generated predictions, published forecast rows, fixture bindings and verified settlements.
2. New writes must reject missing, blank or unregistered sport identifiers. Do not infer sport from team names, competition labels, provider IDs, market IDs or account configuration.
3. Treat the composite identity of a forecast as account + sport + forecast ID. Treat match references as sport + canonical match ID.
4. Enforce that a fixture binding and settlement use the same sport as the referenced published forecast. Enforce this in SQLite constraints/triggers or transactional application checks, not only in UI code.
5. Preserve historical records with an explicit unresolved state during migration. A nullable compatibility column is acceptable only while all legacy NULL rows are excluded from sport-specific queries, model training, publication and settlement.
6. Backfill only with source-backed evidence. Record the evidence reference, reviewer and migration timestamp. Quarantine unresolved rows; never relabel them as football by default.
7. Keep existing account-level access isolation and immutable publication/settlement guarantees.

## Migration sequence

1. Inventory every constructor and writer for prediction requests, predictions, published forecasts, fixture bindings and verified settlements.
2. Add nullable `sport_id` columns to existing SQLite tables and create indexes on sport + account + forecast or match keys. Do not create indexes before compatibility columns exist on older databases.
3. Update all new-write APIs to require and validate registered sport IDs.
4. Add database-level consistency checks so a binding or settlement cannot attach a different sport to a forecast.
5. Preserve old forecast IDs and payload hashes. Do not rewrite immutable payload JSON or existing settlement history to fabricate scope.
6. Add a read-only migration audit reporting null/blank/unknown sport IDs, cross-sport binding mismatches, duplicate composite identities and orphaned records.
7. Run the complete test suite against both fresh and pre-migration database fixtures.
8. Keep all non-football sports disabled until their event data, market contracts, settlement definitions and chronological validation are independently ready.

## Required regression tests

- Same forecast ID can exist in two sports only when account and sport composite keys permit it; duplicate identity within one account/sport is rejected or idempotently reused only for byte-identical payloads.
- A forecast in one sport cannot bind to a match in another sport.
- A settlement cannot change the sport, market or canonical match identity of its forecast.
- Legacy rows remain readable for audit but are excluded from sport-scoped publication and settlement.
- Unknown and blank sport IDs fail before any database mutation.
- Reopening an old database adds columns and indexes without changing existing row IDs, payload hashes, timestamps or settlement data.
- Account isolation remains intact across all sport-scoped reads and writes.
- Append-only triggers continue to reject updates and deletes.

## Release gate

Do not enable multi-sport forecast publication until the prediction contracts, persistent ledger, fixture binding, settlement verifier, API serialization and audit all enforce the same explicit sport identity. Passing a schema audit alone is insufficient. Football's own data-truth and point-in-time validation gates remain independent prerequisites.
