# Training dataset quality gates

TRAINING-03 adds a deterministic statistical assessment for the materialized
research dataset. Call `assess_training_dataset_quality` with explicit policy
thresholds; thresholds are caller policy, not hidden universal defaults.

The report includes, per split:

- binary class counts and minority-class rate;
- competition distribution and kickoff calendar-year coverage;
- null concentration by feature path and across all feature leaves;
- exact duplicate feature-vector rate;
- failures against minimum split size, minimum per-class count, maximum
  missing-value rate, and maximum exact-duplicate rate.

The evaluator rejects malformed splits, duplicate target IDs, non-binary
labels, and missing feature mappings. It does not change the dataset.

## Known limits

The materialized row contract has no country field, so country coverage is
explicitly unavailable rather than inferred from competition identifiers.
Calendar years are reported instead of claiming competition-specific seasons;
season boundaries differ by competition and are not present in the schema.
Near-duplicate detection is not performed because no validated distance metric,
feature scaling policy, or domain tolerance has been approved. Exact duplicate
feature vectors are measurable without those assumptions.

A passing score means only that all three splits passed the supplied quality
policy. It is not evidence of representative sampling, source licensing,
predictive skill, leakage-free model selection beyond upstream contracts, or
production readiness. No rebalancing, imputation, scaling, model fitting,
evaluation, forecasting, or deployment authorization is performed.
