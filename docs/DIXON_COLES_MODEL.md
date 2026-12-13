# Dixon-Coles score probability layer

`dixon_coles_score_model` applies the Dixon-Coles low-score dependence
correction to caller-supplied home and away expected-goals rates.

The correction changes only the 0-0, 0-1, 1-0, and 1-1 cells. It then derives
full-time 1X2, double chance, draw-no-bet conditional probabilities, BTTS,
team scoring, common total-goals lines, and a correct-score grid with an
exhaustive residual `other` bucket.

## Rho governance

The function requires an explicit `rho`. It does not estimate rho or silently
use a default. The admissible interval is checked for each pair of expected-goal
rates so all four correction factors remain strictly positive.

A production rho estimator must be trained only on results available before
each forecast cutoff. It must be re-estimated within every rolling-origin
training window, never using evaluation-window results. A single hand-picked
rho is useful for unit tests and research only, not production calibration.

## Limitations

- This is a probability layer, not a complete fitted Dixon-Coles training pipeline.
- The input expected-goals rates still require independently validated model
  fitting and provenance.
- The score matrix is numerically truncated at conservative Poisson tails and
  normalized for the negligible omitted mass.
- This code does not establish market accuracy, calibration, or profitability.
