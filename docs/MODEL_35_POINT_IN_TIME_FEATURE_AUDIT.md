# MODEL-35 — Point-in-time feature leakage audit

## Scope

Adds an auditable contract for feature snapshots used to train the candidate dataset and generate Over 2.5 forecasts on a separate holdout dataset.

## Checks

- Verified MODEL-26 training and holdout manifests with the correct partition roles.
- Training settlement cutoff and window end cannot exceed the declared training cutoff.
- Training cutoff must precede the holdout window.
- Training and holdout fixture identifiers must be disjoint.
- Exact fixture × declared-feature coverage; duplicate and undeclared snapshots are rejected.
- Every training feature's source-availability and observation timestamps must be no later than the training cutoff.
- Every forecast feature must be available and observed no later than forecast generation.
- Every forecast generation timestamp must precede fixture kickoff.
- Deterministic, content-addressed audit report.

## Limitations

All feature rows, source references, timestamps, and the feature catalogue are caller-supplied. The audit does not authenticate provider publication times, inspect model code or caches, verify that the declared feature catalogue includes every consumed feature, or prove that the training pipeline excluded all ineligible records.

It validates supplied temporal assertions; it is not independent proof of point-in-time integrity. Real provider data and pipeline-level evidence are still required.

## Safety boundary

Research-only. No model training, champion selection, forecasting activation, or production deployment is performed or authorized.
