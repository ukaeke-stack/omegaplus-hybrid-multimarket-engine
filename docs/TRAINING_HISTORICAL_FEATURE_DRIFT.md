# Historical feature stability and drift detection (TRAINING-07)

TRAINING-07 adds a read-only diagnostic comparing each feature's training
distribution with validation and test distributions in chronological order.

## Input contract

Each of the three non-empty splits contains rows with a unique
`target_match_id`, timezone-aware `target_kickoff_utc`, and a non-empty
`features` mapping. Feature values must be finite numbers or null. A missing
feature key is treated as null. The latest training timestamp must not exceed
the earliest validation timestamp, and validation must end no later than test
begins. The splits are treated as already curated; this module does not split
or reorder records in the source dataset.

## Diagnostics

- Population Stability Index (PSI) compares validation/test values against
  training-reference quantile bins. Duplicate quantile boundaries are
  collapsed; additive smoothing makes empty bins finite.
- Missingness drift is the absolute change in null/missing rate relative to
  training.
- Features with too few non-null values in either reference or comparison
  windows are explicitly unassessable and fail closed.
- Thresholds and window boundaries are included in the deterministic report.

Default alert thresholds are PSI > 0.20 and absolute missingness-rate change
> 0.10. These are screening defaults, not universal statistical guarantees.
PSI is sensitive to sample size, binning, feature distribution, and upstream
feature definitions. It does not establish causality, predictive value, or
concept/label drift. Small datasets should be interpreted cautiously.

The audit does not mutate data, retrain models, alter features, or authorize
model training, evaluation, forecasting, or production deployment. A passing
report is only evidence that the supplied feature distributions did not breach
the configured screening thresholds.
