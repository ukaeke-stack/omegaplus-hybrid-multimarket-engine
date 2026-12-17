# MODEL-33 — Calibration stress grid

## Purpose

MODEL-33 adds a reproducible named-scenario runner around MODEL-32. It is
intended to make sensitivity analysis across cluster counts, cluster-size
imbalance, within-cluster noise, shared-cluster noise, and null/non-null
effects easier to run and compare.

Each scenario reports the standalone one-sided sign-flip rejection frequency,
the separate joint sign-flip-plus-positive-bootstrap-bound frequency, and
bootstrap interval coverage. Monte Carlo standard errors and two-sided 95%
Wilson intervals are reported separately for each proportion. Scenario seeds are deterministic
and distinct by position. The aggregate report fingerprints the scenario
outputs and their underlying MODEL-32 report fingerprints.

## Interpretation

Monte Carlo intervals describe finite simulation-run variability. They do
not quantify uncertainty about whether the assumed data-generating process
resembles football fixtures. In particular, all scenarios inherit MODEL-32's
exchangeable clusters and Gaussian shared-shock assumptions. They do not
cover heavy-tailed or asymmetric cluster effects, multiway dependence, or
cross-cluster team/time dependence.

The standalone sign-flip rejection frequency and the joint gate frequency
are distinct estimands. Only the former is the empirical rejection frequency
of the sign-flip test; the latter additionally requires a positive bootstrap
lower bound. Under centered-exponential shocks, sign symmetry is violated, so
the sign-flip rejection frequency is a stress diagnostic rather than a valid
nominal type-I error estimate. The bootstrap coverage result is reported
separately.

## Safety boundary

The grid is synthetic methodology research only. It does not consume
historical football data, validate source rights or labels, access a protected
holdout, train a model, select a champion, activate forecasting, or authorize
deployment. Scenario design and parameter values require independent
preregistration for any formal methodological study.
