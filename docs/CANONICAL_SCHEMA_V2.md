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

## Feature dataset builder

`build_v2_feature_dataset()` constructs pre-match Over 2.5 examples from
timestamp-precision v2 records. It reports date-only exclusions and keeps
same-kickoff fixtures out of one another's histories. Team aliases are applied
only through the explicit, scope-aware `TeamMapping` registry; unresolved names
remain distinct rather than being fuzzy-merged. Historical results are included
only when their recorded retrieval/availability timestamp is strictly before
the target fixture's kickoff; a past kickoff alone is insufficient evidence
that its result was knowable at prediction time.

Training use is fail-closed. Callers must pass an explicit
`approved_training_licences` allowlist. The empty default yields no examples.
Rows outside that normalized allowlist are excluded both as targets and from
historical feature windows. The result reports timestamped rows,
training-eligible rows, date-only exclusions, and licence exclusions. This
allowlist is an operator policy input, not a legal determination; source terms
must still be reviewed.

The `build_v2_walk_forward_inputs()` adapter pairs the builder's eligible
feature examples with evaluation outcomes derived from the same source rows.
It carries each row's recorded result-availability timestamp into the
walk-forward evaluator, so the feature and label cohorts share the same
explicit licence allowlist and timestamp-precision eligibility rules. Rows
with impossible result-availability timestamps are rejected.

This adapter does not train a model, generate forecasts, or establish a
complete backtest. Callers must still provide frozen forecasts with
prediction-time generation and model-fit timestamps, define chronological
evaluation windows, and report independent-cohort performance and uncertainty
before any model or market can be considered for promotion.

The v1 pipeline remains operational and unchanged. V2 records are not
automatically mixed into v1 imports or training.
