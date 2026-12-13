# Leakage-safe Dixon-Coles rho estimation

`fit_dixon_coles_rho` estimates the low-score dependence parameter by
conditional maximum likelihood. It accepts pairs of archived expected-goals
forecasts and settled match records.

## Required point-in-time provenance

For every forecast, the model-fit cutoff must be no later than the forecast
generation timestamp, and the forecast generation timestamp must be strictly
before kickoff. A result is eligible only when both kickoff and result retrieval
are strictly before the requested rho fit cutoff. Forecasts are joined to
results by unique match ID; missing pairs and duplicate IDs fail closed.

This avoids fitting expected-goals rates from the same match outcomes whose
low-score dependence is being estimated. The estimator does not manufacture
historical forecasts from today's model. It requires genuinely archived
pre-match forecasts with their timestamps.

## Estimation

The conditional likelihood optimizes the Dixon-Coles low-score correction
parameter over the common interval that keeps every observed correction factor
strictly positive. A deterministic bounded golden-section search is used.
The caller must set a minimum sample threshold; the default is 50 pairs.

## Limitations and governance

- A correct timestamp contract does not prove the forecast archive is authentic.
  Source lineage, model version, feature snapshot, and immutable storage still
  require auditing.
- Do not use a match's final result to generate that match's historical xG
  forecast.
- Refit rho independently at every rolling-origin boundary.
- Do not estimate rho on evaluation fixtures or tune it against final test data.
- This estimator is not yet wired into the rolling-origin comparison; integration
  must compare independent Poisson, time-decayed Poisson, and Dixon-Coles on the
  same unseen fixtures.
- No accuracy or profitability claim follows from implementing this estimator.
