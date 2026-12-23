# Sport-scoped forecast and settlement ledger migration

## Current implementation status

The account forecast ledger now uses composite sport-aware identities for published forecasts, fixture bindings and verified settlements. The forecast key is `(account_id, sport_id, forecast_id)`; binding references and settlement uniqueness follow the same sport scope. A single account can reuse a forecast ID in different sports without collisions.

New forecast, binding and settlement writes require a registered explicit sport identifier. Database triggers enforce registered scope and cross-table sport consistency. Result consensus requires authenticated result sources to agree on the same registered sport and carries that identity into canonical consensus records and fingerprints.

## Legacy data handling

- Existing forecast, binding, settlement and match-observation rows without evidence-backed sport identity remain NULL.
- Legacy NULL rows are retained for audit and compatibility; they are not automatically relabelled as football.
- Fixture observations no longer receive an implicit football default. New fixture writes require an explicit registered `sport_id`.
- The API-Football adapter explicitly supplies `sport_id="football"` because the provider adapter is football-specific.
- Historical fixture rows migrated from schemas without a sport column remain NULL. No inference is performed from provider name, team names, competition or product defaults.
- Backfill is permitted only with independently reviewable source evidence and must preserve original IDs, timestamps, provenance and immutable history.

## Integrity and validation

- Forecast, binding and settlement identities are composite across account and sport.
- Foreign keys and triggers prevent a binding or settlement from attaching to a forecast in another sport.
- Legacy NULL identities retain partial unique indexes so historical IDs remain unambiguous.
- Forecast pagination uses a deterministic composite cursor and supports an explicit sport filter.
- The migration test suite covers legacy identity preservation, cross-sport ID reuse, pagination, referential integrity, append-only guards and mismatched settlement/binding rejection.
- The read-only schema audit remains an inventory aid: table-name heuristics are not semantic proof, and nullable or unresolved historical rows still fail the strict multi-sport release gate.

## Release gate

This work does not enable non-football forecast publication. A second sport remains disabled until every in-scope persistent store and API contract carries explicit non-null sport scope, provider identity mappings and settlement semantics are validated, and independent chronological data validation is satisfied. MODEL-12 historical training eligibility remains blocked by missing kickoff/result-availability timestamp evidence; a successful software test suite does not resolve that data limitation.
