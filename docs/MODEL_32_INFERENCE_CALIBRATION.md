# MODEL-32 — Statistical inference calibration

## Purpose

MODEL-32 adds a reproducible Monte Carlo diagnostic for the clustered inference
procedure used by MODEL-29/MODEL-31. It measures empirical rejection frequency,
percentile-bootstrap interval coverage, average interval width, and average
estimated improvement under a declared synthetic data-generating process.

## Data-generating process

Each repetition generates exchangeable clusters. Fixture-level paired Brier
improvements contain a common Gaussian cluster shock plus independent
within-cluster Gaussian noise. Optional log-uniform cluster-size variation
creates unequal cluster sizes. The target estimand is the fixture-weighted mean.

For each repetition, the simulator resamples whole clusters for a 90% percentile
interval and independently flips one sign per cluster for a one-sided test.
Reported rejection requires both p <= 0.05 and a positive lower interval bound.

## Interpretation

This is a method diagnostic, not football-model validation. It does not use
historical matches, train a model, inspect a protected holdout, select a
champion, activate forecasts, or authorize deployment. Simulation results are
conditional on the stated synthetic distribution and parameter values.

The sign-flip test requires symmetric cluster-level null contributions. The
bootstrap assumes exchangeable clusters. Neither assumption follows merely
from pairing fixtures or constructing connected components. A proper study
must run a preregistered grid over cluster counts, cluster-size imbalance,
within-cluster correlation, tail behavior, and alternative effect sizes, and
compare empirical operating characteristics with nominal levels.

## Safety boundary

No provider authentication, source rights, label truth, real-data dependence
structure, or predictive superiority is established. Synthetic passing tests
validate implementation only.
