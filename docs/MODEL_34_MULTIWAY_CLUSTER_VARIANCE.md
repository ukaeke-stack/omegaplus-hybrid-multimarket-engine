# MODEL-34 — Multiway clustered mean variance

## Purpose

MODEL-34 adds an inclusion-exclusion multiway cluster sandwich variance
estimator for an intercept-only, fixture-weighted mean. It accepts one
caller-supplied cluster label per observation for each dependence dimension
and computes all non-empty intersections with alternating inclusion-exclusion
signs.

For two dimensions, the numerator is the sum of squared cluster scores for
each dimension minus the sum for their intersections. Higher dimensions
continue the alternating inclusion-exclusion pattern.

## Scope and limitations

This is a variance component, not a complete inference procedure. It does not
supply degrees of freedom, finite-sample corrections, confidence intervals,
p-values, bootstrap resampling, or candidate-versus-baseline evaluation.
Negative estimates are preserved and surfaced with no standard error rather
than silently clipped.

Each dimension assigns one label per fixture. This does not directly model
multi-membership dependence such as a fixture belonging to both a home-team
and away-team cluster within the same dimension. Callers must choose a valid
representation and independently justify the dimensions and labels.
The estimator does not establish that all relevant dependence has been
captured.

## Evidence boundary

Research-only statistical infrastructure. It does not consume historical
football data, validate provenance, authenticate cluster labels, access a
protected holdout, train models, select a champion, activate forecasting, or
authorize production deployment.


## Guarded asymptotic interval

The `multiway_clustered_mean_inference` wrapper now adds a two-sided
asymptotic normal Wald interval and two-sided normal-approximation p-value
for testing a zero mean. By default it refuses inference unless every
clustering dimension contains at least 30 distinct clusters. The threshold
is configurable and is explicitly a conservative operational heuristic,
not a guarantee of valid coverage. It also refuses to calculate an interval
when the inclusion-exclusion variance estimate is non-positive.

This is not a genuine finite-sample correction. There is no Satterthwaite
degrees-of-freedom approximation, wild cluster bootstrap, or validated
multiway small-sample method here. The interval is asymptotic and should be
treated as exploratory, especially with unbalanced clusters or few effective
independent units. It is not a model-comparison or forecasting authorization.


## Crossed-cluster coverage stress diagnostics

The module `multiway_cluster_stress.py` adds a reproducible synthetic
coverage experiment for a balanced two-way additive random-effects DGP:
one random effect per cluster in each of two dimensions, plus independent
cell noise. It reports empirical interval coverage, Monte Carlo standard
error, a Wilson interval for the coverage rate, average interval width, and
the number of unavailable intervals.

This is a diagnostic for the exact simulated design only. It does not
validate the procedure under unbalanced clusters, sparse intersections,
three-way dependence, shared-team graph components, serial dependence,
non-Gaussian effects, or real football fixtures. Monte Carlo uncertainty
must be considered when interpreting apparent coverage.


## Unbalanced and temporal stress design

A second synthetic experiment now generates three dependence dimensions:
unbalanced team labels, unbalanced competition labels, and contiguous time
blocks. Observation-level innovations follow a configurable AR(1) process.
Every cluster is represented, and the design requires at least 30 time
blocks so the inference gate can be exercised.

This broadens the diagnostic beyond the balanced crossed design, but it is
not a universal dependence simulation. It still uses one cluster label per
observation in each dimension, additive random effects, and a simple AR(1)
process. It does not represent fixtures that simultaneously belong to
multiple overlapping team entities, arbitrary dependency graphs, season
regime changes, or authentic match-level data.
