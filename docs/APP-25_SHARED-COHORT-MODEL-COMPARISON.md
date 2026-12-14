# APP-25 — Shared-cohort model comparison

## Scope
Adds a deterministic comparison service and read-only dashboard section. Models are compared only on the exact intersection of fixture ID + market key pairs. Model identity includes name and version.

## Integrity rules
- Every model receives metrics over the same shared cohort.
- Duplicate fixture-market evaluations within any model are excluded from the comparison cohort.
- At least two model versions and a configurable minimum shared sample (default 5) are required for a comparable status.
- Below threshold, sample size is shown but the interface does not characterize a model as better.
- No ranking, statistical-significance claim, calibration claim, ROI claim or causal inference is produced.
- This reads existing validated APP-23 records only; it does not ingest results or generate forecasts.

## Verification
Run `node --test tests/app-prototype/forecast-model-comparison.test.js` and the full app prototype CI workflow.
