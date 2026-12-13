# Registered candidate cohort workflow

The run_registered_candidate_cohort function freezes a common dataset, feature version, per-fold fit cutoffs, evaluation windows, benchmark set, holdout identifier and policy version for every candidate before evaluation.

All candidates are evaluated on identical chronological folds. The evaluator applies family-wise interval correction across the candidate/benchmark/metric comparison family. Each candidate then receives immutable fold comparisons and a complete match-level evidence artifact, including its probability forecasts, settled outcomes, calibration diagnostics, paired intervals and the shared cohort ranking/fingerprint.

The workflow appends evaluated lifecycle events only after all comparisons and the full artifact for that candidate have been persisted. A failed evaluation leaves every pre-registered candidate in proposed state. The output is research-only; it cannot approve, promote or deploy a strategy. Use the same evaluation timestamp and identical inputs when retrying a partially completed cohort.
