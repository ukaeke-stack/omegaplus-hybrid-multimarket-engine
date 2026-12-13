# Availability-aware training dataset

## Purpose

The ordinary kickoff-ordered feature builder prevents same-time fixture leakage,
but canonical score columns alone cannot prove when a result became available.
This builder joins canonical fixture identity to the immutable result ledger.

## APIs

- `build_available_training_history(..., training_as_of_utc=...)` materializes
  final, timestamped `MatchRecord` rows observed before a model-fit cutoff.
  It can safely feed the existing expected-goals estimator. Canonical score
  columns are never used as a fallback.
- `build_availability_aware_v2_feature_dataset(...)` creates supervised
  examples whose target labels and historical form features obey result
  availability constraints.

## Temporal rules

- **Training labels:** a fixture is trainable only when its latest provider
  revision at the declared training cutoff is `final`.
- **Pre-match history:** a historical fixture contributes only if its kickoff
  is strictly earlier than the target and its final result was recorded by the
  engine no later than the target kickoff.
- **Late observations:** delayed results are excluded from earlier feature
  vectors even if the fixture itself happened earlier.
- **Corrections:** a correction observed after target kickoff cannot rewrite
  that target's historical feature vector.
- **Voids/provisionals:** void results and unsettled results are not training
  labels. Provisional or unavailable historical results do not contribute to
  rolling team form.
- **Provider identity:** result lookup uses the canonical row's exact source.
  Provider reconciliation and authority ranking remain separate tasks.

## Performance

`ResultVersionIndex` validates the ledger once and supports provider-scoped
as-of lookups using binary search. Reuse one index for a dataset build rather
than revalidating and scanning the entire revision ledger for each fixture.

## Interpretation limits

These controls provide temporal availability safeguards; they do not prove
that provider data is complete, accurate, correctly licensed, or representative.
Record the training cutoff and provider source with every model dataset artifact.
Calibration, chronological validation, and source coverage audits remain
mandatory before model approval.
