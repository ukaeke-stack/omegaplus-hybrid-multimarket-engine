# MODEL-24 — Retraining candidate validation gates

## Purpose

Validate a supplied, preregistered, paired baseline-versus-candidate evaluation
record before it can be considered for a separate champion review. Checks cover
evidence schema and fingerprints, candidate/baseline identity, distinct training
snapshots, training cutoff before the holdout period, evaluation after the
holdout period, paired use of the same holdout, minimum sample size, declared
metric direction, minimum observed improvement, confidence-interval lower
bound, and paired-test p-value.

## Hard boundary

This component consumes reported metrics and attestations; it does not calculate
the paired test, confidence interval, model metrics, or dataset fingerprints.
It does not load data or train models. Every supplied verification flag and
statistical output remains caller-attested and must be independently audited.

A passing report is research evidence only. It does not select a champion,
authorize forecasting, or authorize production. Champion selection and
promotion remain separate authorization decisions.

## Real-data requirements

Before any real OMEGAPLUS candidate can pass a defensible release review, the
evaluation must be reproducible from authorized historical fixtures, point-in-
time feature snapshots, settled labels, preregistered model artifacts, and
independently verified protected holdout lineage. Synthetic test fixtures only
verify software behavior; they do not demonstrate predictive superiority.
