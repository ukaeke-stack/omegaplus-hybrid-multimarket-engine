# Registered strategy experiment execution

The evaluate_registered_experiment function binds a pre-registered immutable experiment manifest to the rolling-origin evaluator and append-only registry.

Freeze the candidate, dataset fingerprint, feature version, fit cutoff, chronological evaluation windows, benchmark IDs, metric names, holdout identifier and policy version before evaluation. Supply folds that exactly match those windows and an explicit mapping from evaluator baseline keys to manifest benchmark IDs.

The orchestration stores one immutable comparison for every fold/benchmark pair and a complete match-level evidence artifact containing forecasts, outcomes, calibration diagnostics, metrics, paired intervals and the evaluator fingerprint. Only after all evidence is persisted does it append the evaluated lifecycle event. The result remains research-only and is never promotion-eligible.

Use the same evaluated_at_utc when retrying a partially completed operation. The registry accepts identical retries and rejects conflicting replacements. Keep the final holdout outside the supplied folds; this function does not open it or authorize promotion.
