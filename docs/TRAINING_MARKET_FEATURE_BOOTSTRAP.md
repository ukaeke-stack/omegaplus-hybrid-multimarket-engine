# TRAINING-14 — Feature Selection Bootstrap Confidence and Sampling Uncertainty

## Purpose

Estimate how sensitive each market's descriptive feature-relevance ranking is to sampling variation within the supplied training partition. The audit reports top-k selection frequency, association-sign frequency, association and rank summaries, and support coverage.

## Input and method

Call `audit_market_feature_bootstrap(training_rows, market_ids=...)` with the TRAINING-11 row schema: unique `row_id`, a `features` mapping of finite numeric values or nulls, and a `targets` mapping of market IDs to binary 0/1/null values.

For each market, rows with a non-null target are separated into the two observed target classes. Each resample draws with replacement independently within each class. The draw size for each class is the observed class count multiplied by `sample_fraction`, rounded to the nearest integer, with a minimum of one. This preserves class representation while retaining bootstrap sampling variation. A local pseudorandom generator seeded by `random_seed` makes repeated calls reproducible without changing global random state.

The existing market feature relevance audit is run on each resample. Feature top-k selection frequency uses all requested resamples as its denominator. Association means, medians, quantiles, sign frequencies and rank summaries use only resamples where the feature has sufficient feature/class support and a defined association. Support rates make that denominator difference explicit.

## Interpretation

- High top-k selection frequency indicates the feature repeatedly appears near the top under this resampling scheme; it is not proof of predictive value.
- Association sign frequency describes direction consistency among valid resamples.
- Quantiles are descriptive bootstrap sampling intervals conditional on the supplied training data. They are not guarantees of population coverage, calibrated forecast confidence, or predictive-performance confidence intervals.
- Low association support indicates that a feature often cannot be estimated under the configured sample thresholds.

## Boundaries and limitations

This is a training-only diagnostic. It does not use validation/test data, fit or evaluate models, automatically select/remove features, generate forecasts, or authorize production use. Bootstrap uncertainty is distinct from TRAINING-12 chronological-window stability and TRAINING-13 configuration sensitivity.

Resampling cannot repair biased or unrepresentative source data, feature leakage, poor timestamps, label errors, temporal drift, or source licensing/provenance issues. Results depend on the observed training sample and the chosen class-stratified scheme, sample fraction, thresholds, top-k and random seed. Use only after dataset integrity and temporal leakage checks have been addressed.
