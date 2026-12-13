# Immutable result-version snapshots and bundle audit

The canonical match v2 row represents the current imported score, not a complete
history of corrections. Historical evaluation therefore uses two separate
artifacts:

1. The availability ledger records when a specific result version was evidenced
   as available, plus retrieval time, method, provider and evidence reference.
2. The result-version snapshot stores the score payload for that exact
   `(match_id, version_id)` key.

## Score snapshot format

The exact CSV header is:

`match_id,version_id,home_goals,away_goals`

Version IDs are supplied by the source/evidence workflow. The engine does not
derive them from scores or timestamps because that could conceal corrections
or create false historical identity.

## Bundle audit

Run `omegaplus-audit-result-versions` after preparing all three inputs:

- canonical match v2 CSV;
- result availability ledger CSV;
- immutable result-version score CSV.

The command fails if any availability version lacks a score snapshot, any score
snapshot lacks an availability entry, or any referenced fixture is absent from
the canonical match snapshot. On success it writes a JSON audit with counts and
a deterministic SHA-256 digest of the normalized score-version rows.

The digest detects later file-content changes; it does not authenticate source
evidence. A reviewer must still verify that evidence references and availability
timestamps are genuine. A complete structural audit is necessary but not
sufficient for a valid historical backtest.

## Strict evaluation

Pass the loaded `CanonicalResultVersion` rows and the corresponding
`ResultAvailability` ledger to strict feature construction and walk-forward
evaluation. Strict mode requires an exact score snapshot for every visible
version. Missing snapshots fail closed. Bulk retrieval timestamps are never
treated as publication timestamps.
