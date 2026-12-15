# Chronological historical dataset partitions

`build_chronological_historical_partitions` assigns already-eligible canonical
match records to deterministic, non-overlapping time windows:

- **Train:** kickoff strictly before `validation_start`.
- **Validation:** kickoff at or after `validation_start` and strictly before
  `test_start`.
- **Test:** kickoff at or after `test_start` and strictly before `test_end`.

All boundaries must be timezone-aware. The windows are half-open, and records
with the same kickoff timestamp necessarily land in the same partition. Rows
that failed the upstream eligibility manifest retain their exclusion reasons;
eligible rows outside the requested time range are separately excluded.

The partition fingerprint binds the upstream eligibility fingerprint, all
three boundaries, assignments, and exclusions. Per-partition competition and
season counts are included to expose distribution differences rather than
silently assuming representative coverage.

## Leakage controls and limits

This module only assigns match-level membership. It does not construct
training examples or features. For each target match, feature generation must
use only source observations demonstrably available before that target's
kickoff; the target's own final score and all later observations must be
excluded from its feature vector. A global partition assignment is not proof
that a feature matrix is leakage-safe.

The function does not independently verify commercial licences, assess
statistical representativeness, train models, generate forecasts, or authorize
model training or production use. Both `training_examples_built` and
`model_training_authorized` remain false.
