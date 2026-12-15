# MODEL-01 — Dixon-Coles rho fitting

## Scope

This stage adds a deterministic, dependency-free maximum-likelihood estimator
for the Dixon-Coles low-score correlation parameter `rho`. It does not fit
team attack/defence strengths, home advantage, time decay, or expected-goals
rates. Those rates are required as inputs and must already have been generated
point-in-time for each historical fixture.

## Estimation

The estimator maximizes the product of independent Poisson scoreline
likelihoods multiplied by the standard Dixon-Coles `tau` correction for
0-0, 0-1, 1-0 and 1-1. A bounded golden-section search is used over the
intersection of all training-row constraints that keep the four `tau`
factors non-negative. It rejects observations at or after the fit cutoff and
requires timezone-aware timestamps. It does not silently filter future rows.

The default minimum sample is 100 observations. This is an engineering guard,
not a statistical guarantee of adequacy; sample sufficiency must be assessed
by competition and season coverage, uncertainty and stability checks.

## Interpretation and limitations

A successful fit means only that `rho` was numerically estimated for the
supplied observations and supplied expected-goals rates. It does not prove
predictive skill, calibration, or production readiness. The estimator trusts
the caller's rate provenance and does not independently detect leakage in
how those rates were generated. The returned fit metadata identifies the
cutoff, row count, feasible bounds, likelihood, iteration count and
convergence status.

Next validation must compare fitted Dixon-Coles against the independent
Poisson baseline on chronological validation and untouched test periods,
including log loss, Brier score, calibration, confidence intervals and
competition/season segments. No real historical dataset was fitted in this
engineering change.
