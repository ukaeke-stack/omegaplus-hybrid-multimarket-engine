# Rolling-origin market evaluation

This layer extends single-period market calibration evaluation by repeating the
fit-and-test procedure across multiple chronological origins.

## Procedure

For each origin:
1. Fit a fresh temperature scaler using only that origin's calibration block.
2. Freeze the scaler.
3. Score raw and calibrated probabilities on the later test block.
4. Retain the origin's dates, sample sizes, fitted temperature, and metric deltas.

Test windows must be strictly chronological and non-overlapping. Calibration blocks
may expand over time and may include earlier completed test periods, but may not
include the current or a future test period. Each origin's calibration end must
strictly precede its test start.

## Reporting

The report contains per-origin log loss, Brier score, and accuracy; pooled metrics
over all test observations; and descriptive mean, standard deviation, minimum, and
maximum of the per-origin metric deltas. Pooled metrics weight every test row
equally. Origin dispersion is descriptive, not a confidence interval or a
significance test.

## Release restrictions

- Run each exact market ID and line independently.
- Require source-backed point-in-time availability for fixtures, odds, features,
  and settlement labels before treating the results as historically valid.
- Preserve model, feature, data-source, and market-catalogue versions per origin.
- Include multiple competitions and seasons before making broad deployment claims.
- Compare against timestamp-matched bookmaker baselines before any value assessment.
- No market lifecycle status is promoted by this evaluator; no profitability claim
  is produced.

A passing software test only verifies evaluator behavior on supplied inputs. It
does not demonstrate predictive performance.
