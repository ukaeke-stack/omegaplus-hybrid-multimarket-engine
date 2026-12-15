# MODEL-07 — Chronological Dixon-Coles fitting

## Scope
MODEL-07 adds a governed entry point from MODEL-06 training inputs to the
existing bounded Dixon-Coles rho maximum-likelihood estimator. It estimates
rho only; expected-goals rates remain externally assembled point-in-time
features. It does not fit team attack/defence strengths.

## Controls
- Explicit runtime `training_authorized=True` is required; default is deny.
- Only MODEL-06 observations are accepted. Validation and test partitions are
  not arguments to this API.
- Input observations must be chronologically ordered and strictly before the
  governed fit cutoff.
- The source example count must equal the observation count and meet the
  configured minimum (default 100).
- The existing rho fitter is reused; non-convergence and non-finite diagnostics
  fail closed.
- Evaluation, forecasting, and production authorization remain false.
- Scope remains `over_2_5`.

## Limitations
This is a fitting pipeline implementation, not a trained production model.
No verified historical dataset, validation comparison, calibration evidence,
or out-of-sample performance claim is included. The explicit approval flag is
an execution gate, not a substitute for data governance or human review.
