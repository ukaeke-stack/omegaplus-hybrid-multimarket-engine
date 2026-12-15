# MODEL-11: Regularized team attack/defence expected-goals rates

## Objective
Add a genuinely distinct expected-goals rate estimator. MODEL-11 uses a
competition-specific Poisson likelihood with shared team attack and defence
effects plus a home-advantage term. L2 regularization stabilizes sparse team
effects. It does not duplicate the existing venue-split shrinkage estimator
or the independent-Poisson score-distribution layer.

## Fitting contract
- One competition per fit; at least 20 eligible historical matches and four teams.
- Both kickoff and result-availability timestamps must be strictly before the
  fit cutoff. Future or late-available records are excluded.
- Team effects are fitted jointly by deterministic penalized Poisson likelihood.
- Unknown teams at prediction time receive neutral (zero) team effects.
- The optimizer must converge; otherwise fitting fails closed.
- The model emits home and away expected-goals rates only.

## Independent benchmark protocol (not yet executed)
The executable rolling-origin harness is in `validation.expected_goals_benchmark`.
It compares MODEL-11 against the baselines below and emits fold-level and pooled
metrics. The caller must supply chronological cutoffs; the time-decay half-life
and prior strength must be selected on separate validation data, not the scored folds. The harness requires these values explicitly rather than silently choosing defaults.

The benchmark compares MODEL-11 against:
1. the existing train-only venue-split shrinkage estimator in
   `models.expected_goals`;
2. a competition-average rate baseline;
3. the existing time-decayed venue-split rate estimator, with its half-life
   selected on validation data only.

Use rolling-origin chronological folds, refit every candidate inside each
training fold, and score only later fixtures. Report rate MAE/RMSE for home and
away goals, plus Over 2.5 Brier score and log loss after passing the rates
through the existing independent-Poisson distribution. Publish fold-level
sample sizes, coverage, uncertainty intervals, and calibration diagnostics.
Do not tune on the final holdout. Market-implied comparisons require timestamped
odds and are omitted when those data are unavailable.

## Status and limitations
This PR implements the new estimator, a chronological benchmark harness, and
synthetic contract tests. The harness has not yet been run on an independently
verified real-world dataset; no performance gain
is claimed. Synthetic fixtures verify code behavior, not predictive skill.
Over 2.5 remains the only research-enabled market. The model is not authorized
for forecasting, promotion, or production.
