# Canonical match schema v2

Schema v2 is additive. The existing v1 MatchRecord contract, CSV importer,
snapshots, and manifests remain unchanged, so existing datasets and model code
are not silently reinterpreted.

## New contract

- `match_date` is the calendar date reported by the source.
- `date_precision=date` requires `kickoff_utc=null`.
- `date_precision=timestamp` requires an explicit timezone-aware `kickoff_utc`.
- Row-level `upstream_source`, `upstream_source_url`, and `upstream_licence`
  are retained alongside the engine's registered `source`.
- CSV snapshots use the exact v2 column header and deterministic match-ID ordering.
- Round-trip parsing validates the schema, timestamps, scores, required provenance,
  duplicate IDs, and date/kickoff consistency.

## Feature-pipeline bridge

The v2 module exposes `to_feature_match_record()` as a deliberately narrow bridge
to the existing kickoff-ordered feature pipeline. It accepts only records whose
date precision is `timestamp` and whose kickoff timestamp is timezone-aware.
It preserves the match identity, competition, teams, result, source, and UTC
timestamps when creating the legacy feature record.

Date-only records are rejected. Assigning them an invented kickoff time would
create false temporal ordering and could leak information across pre-match
feature cutoffs. Such records remain valid canonical historical data, but they
are not eligible for kickoff-sensitive rolling features or timestamp-based
chronological splits.

## Remaining integration work

This bridge does not itself build a training dataset, resolve team aliases,
establish provider licence eligibility, or run model backtests. A future feature
dataset builder must explicitly filter or report date-only exclusions, apply
reviewed team mappings, construct each target's features using strictly earlier
completed matches, and split on verified kickoff timestamps. The caller must
also keep the training-licence allowlist explicit; canonical inclusion does not
imply permission to train.

The v1 pipeline remains operational and unchanged. V2 records are not
automatically mixed into v1 imports or training.
