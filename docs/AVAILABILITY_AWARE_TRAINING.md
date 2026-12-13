# Availability-aware training dataset

## Purpose

The ordinary kickoff-ordered feature builder prevents same-time fixture leakage,
but canonical score columns alone cannot prove when a result became available.
This builder joins canonical fixture identity to the immutable result ledger.

## API

`build_availability_aware_v2_feature_dataset(records, result_versions,
training_as_of_utc=...)` returns the familiar `FeatureExample` records plus
explicit exclusion counters.

- **Training labels:** a fixture is trainable only when its latest provider
  revision at the declared training cutoff is `final`. Scores come from that
  immutable revision, never from the canonical fixture's score columns.
- **Pre-match history:** a prior fixture contributes only if its kickoff is
  strictly earlier than the target and its final result was recorded by the
  engine no later than the target kickoff.
- **Late observations:** a delayed result feed is excluded from earlier
  feature vectors even if the fixture itself happened earlier.
- **Corrections:** a correction observed after the target kickoff does not
  rewrite the feature vector for that target.
- **Voids/provisionals:** void results and unsettled results are not training
  labels. Provisional or unavailable historical results do not contribute to
  rolling team form.
- **Provider identity:** result lookup uses the canonical row's exact source.
  Provider reconciliation and authority ranking remain explicit separate tasks.

## Interpretation limits

This builder provides temporal availability controls; it does not prove that
the underlying provider data is complete, accurate, correctly licensed, or
representative. Training cutoff and provider source must be recorded with every
model dataset artifact. Calibration, chronological validation, and source
coverage audits remain mandatory before model approval.
