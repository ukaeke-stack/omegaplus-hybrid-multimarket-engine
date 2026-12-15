# MODEL-05 — Dixon-Coles dataset readiness audit

## Scope

MODEL-05 audits the materialized MODEL-04 dataset before any statistical model
is fitted. It checks split structure, unique targets, chronological boundaries,
minimum sample thresholds, numeric feature validity, missingness, constant
columns, duplicate feature vectors, and suspicious feature names.

## Interpretation

- The default minimums (500 train, 100 validation, 100 test) are conservative
  operational gates, not universal statistical sufficiency guarantees. They
  must be reviewed against competition coverage, season coverage, and the
  effective number of independent teams/seasons.
- Missingness above 20% is reported as a warning; entirely missing columns
  block the audit.
- Feature names suggesting target or post-result information block readiness
  for manual investigation. Name screening is not proof of leakage or its
  absence.
- Exact duplicate feature vectors are reported for investigation, not
  automatically removed.
- Chronological train, validation, and test windows must not overlap.

## Known limitations

The audit cannot independently verify point-in-time availability inside
feature provenance, source licence validity, canonical team identity mapping,
or source rights. It cannot detect leakage hidden in a numeric feature's
values or undocumented semantics. Those require upstream evidence and a
separate feature dictionary/provenance review.

## Authorization boundary

This stage performs no imputation, scaling, feature selection, model fitting,
hyperparameter search, evaluation, forecasting, or deployment. A passing
structural audit means only that the artifact can proceed to governed human
review. It does not authorize model training or enable any betting market.
Over 2.5 remains the only research-enabled market.
