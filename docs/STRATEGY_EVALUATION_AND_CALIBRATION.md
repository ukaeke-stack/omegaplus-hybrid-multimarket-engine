# Strategy evaluation and calibration diagnostics

The strategy evaluation package is research tooling. Its output is not a production forecast approval or a model-promotion decision.

## Rolling-origin evaluation

Use `EvaluationFold` to predeclare a UTC fit cutoff and a non-overlapping evaluation interval. Training records must have both kickoff and result-availability timestamps strictly before the fit cutoff. A result becoming available after kickoff is not backdated into the training set.

`evaluate_rolling_origin` refits a candidate on each fold and scores the same evaluation fixtures for the candidate, optional champion, and training-only prevalence baseline. It reports Brier score and log loss, fold-level sample sizes, competition-level breakdowns, reliability bins, and an evidence fingerprint.

## Candidate cohorts

`evaluate_candidate_cohort` applies a Bonferroni family-wise confidence correction over candidate × benchmark × metric comparisons. Candidate rankings are descriptive only. A candidate is not a proven improvement simply because it ranks first; its adjusted paired intervals must be interpreted alongside sample size, calibration, segment stability, and a separate protected holdout.

## Uncertainty and calibration

Paired circular moving-block bootstrap intervals are stratified by rolling-origin fold. The current block length is the ceiling of the square root of the number of observations in each fold. This is a practical approximation for local serial dependence, not a guarantee that all dependence structures are captured. Results should be stress-tested with alternative block lengths and competition/time clustering before any promotion policy relies on them.

Reliability diagnostics use equal-width probability bins. Expected and maximum calibration errors are sample-dependent summaries; empty bins are omitted. They are not standalone promotion gates and can be unstable on small samples.

## Explicitly out of scope

This package does not open or evaluate the protected final holdout, deploy shadow forecasts, approve a champion, or roll back a live model. Those controls must be implemented separately, with immutable evidence and a promotion controller that cannot be bypassed by candidate-generation code.
