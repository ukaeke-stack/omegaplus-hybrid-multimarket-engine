# Canonical match schema v2

Schema v2 is additive. The existing v1 MatchRecord, CSV importer, snapshots, and
manifests remain unchanged, so existing datasets and model code are not silently
reinterpreted.

## New contract

- `match_date` is the calendar date reported by the source.
- `date_precision=date` requires `kickoff_utc=null`.
- `date_precision=timestamp` requires an explicit timezone-aware `kickoff_utc`.
- Row-level `upstream_source`, `upstream_source_url`, and `upstream_licence`
  are retained alongside the engine's registered `source`.
- CSV snapshots use the exact v2 column header and deterministic match-ID ordering.
- Round-trip parsing validates the schema, timestamps, scores, required provenance,
  duplicate IDs, and date/kickoff consistency.

## Compatibility and current limitation

This is a parallel v2 data contract, not an automatic conversion of v1 records.
Existing v1 data remains readable using the v1 importer. V2 records are not yet fed
into training or backtesting; that requires downstream feature and validation code
to consume dates with unknown kickoff time without pretending they have precise
pre-match timing. Date-only records must not be used for kickoff-sensitive features
or time-ordered leakage controls until a defensible ordering policy is defined.
