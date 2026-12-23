# Canonical match v3 sport identity

Date: 2026-12-23

## Why v3 exists

Canonical-match-v2 predates the multi-sport identity boundary. Its CSV schema,
record identity, canonical hash and feature bridge use `match_id` without a
sport namespace. Changing that format in place would silently reinterpret
existing snapshots, so v2 remains unchanged and v3 is introduced as a distinct
contract.

## V3 contract

- Every record has a non-empty `sport_id` that resolves in the registered sport
  catalogue. Catalogue registration does not mean that sport is operational.
- Canonical fixture identity is the composite `(sport_id, match_id)`.
- CSV serialization, deserialization, deterministic ordering and SHA-256
  canonicalization all include the sport identifier.
- The WFD conversion assigns `football` explicitly because WFD is a
  football-specific source. Generic v3 construction has no sport default.
- The v3 feature bridge preserves `sport_id` on the existing MatchRecord
  contract. Date-only records remain excluded from kickoff-ordered features.
- The current rolling Over 2.5 feature builder and binary target dataset reject
  non-football v3 records. This prevents basketball or other scores being
  mislabeled as football goals while sport-neutral model contracts are still
  being developed.
- Feature examples carry sport identity. Sport-scoped feature snapshots use
  `omegaplus-feature-values-v2`, include `sport_id`, validate it against the
  catalogue, and use composite identity. Existing unscoped snapshots continue
  to use and verify `omegaplus-feature-values-v1`.

## Compatibility and migration

- Existing canonical-match-v2 CSV files remain v2 and are read only by the v2
  reader. The v3 reader rejects a v2 header.
- No automatic v2-to-v3 conversion is provided because v2 contains no reliable
  sport identity. A migration must obtain explicit source-backed scope or
  reviewer-approved evidence for every row.
- Legacy v2 feature snapshots remain verifiable under the v1 snapshot schema.
  New sport-scoped snapshots use the v2 feature snapshot schema.
- Historical rows with unknown or missing sport scope must remain unresolved;
  no team-name, competition-name, provider-ID or default-based inference is
  permitted. A repeated provider match ID that mixes a scoped v3 row with an
  unscoped legacy v2 row is rejected as ambiguous rather than treated as two
  distinct fixtures.

## Current limitations

- Availability evidence now carries optional registered `sport_id`. Canonical v3
  feature generation requires `(sport_id, match_id)` evidence keys. Legacy v2
  evidence remains explicitly unscoped and cannot satisfy a v3 evidence lookup.
- Binary-market settlement keys now use `(sport_id, match_id)` for canonical
  v3 rows; legacy v2 rows retain match-ID-only keys. The current target builder
  remains football-only, so this does not enable non-football labels.
- Account settlement audit calls require an explicit registered `sport_id`; both
  settlement reads and fixture-binding reads are filtered by that scope. Rows
  with legacy NULL scope are excluded from scoped audits and cannot be silently
  attributed to a sport. Settlement identifier reuse is isolated by sport as
  well as account, matching the composite ledger key.
- Current Over 2.5 feature and binary target builders remain football-only.
- This work does not enable any non-football forecast, provider integration,
  market settlement, or deployment.
- MODEL-12 remains blocked until exact kickoff and independently evidenced
  result-availability timestamps pass the chronological eligibility gate.

- Forecast-page payload JSON cannot override authoritative ledger identity columns (account, sport, market or forecast ID). Unscoped single-record reads fail closed when a forecast or binding ID collides across sports.
