# Availability-safe Over 2.5 walk-forward forecast pipeline

## Purpose

`generate_over25_walk_forward_forecasts` connects the immutable result ledger,
the availability-aware expected-goals fitter, and the independent Poisson
market calculation. It generates forecasts for fixed-origin evaluation windows.
It does not settle outcomes or score model performance.

## Window procedure

For each evaluation window:

1. Normalize the window bounds to UTC and reject overlapping or invalid windows.
2. Set the training cutoff to one microsecond before the window start.
3. Build training history from timestamped fixtures whose final result revision
   was recorded no later than that cutoff.
4. Exclude date-only fixtures, future fixtures, missing/provisional results,
   and void results. Never use canonical score columns as fallback labels.
5. Fit the expected-goals estimator using the same cutoff.
6. Generate predictions for timestamped fixtures in the evaluation window,
   timestamping each forecast at the window start.
7. Convert expected-goals rates into an Over 2.5 probability using the
   independent-Poisson model.

The model is fixed for the entire window. It is not refitted between fixtures
inside that window. Use suitably short windows when a more frequent refit is
required.

## Audit output

Each window reports its fit cutoff, candidate fixture count, generated forecast
count, training-row count, and exclusions for date-only, future, unsettled, and
void training fixtures. Windows below the configured minimum training sample
produce no forecasts and are marked `insufficient_training_history`.

## Evaluation boundary

Pass the returned forecasts to
`evaluate_over25_walk_forward` together with separately settled
`HistoricalOver25Outcome` records. Outcome construction is deliberately kept
outside the forecast generator so that training and scoring labels remain
separate. The evaluator still cannot prove that upstream data provenance,
provider completeness, or all feature transformations are correct; those
require independent audits.

## Current limitations

- This pipeline covers Over 2.5 only.
- It uses the expected-goals estimator with independent Poisson probabilities;
  it is not yet the Dixon-Coles or hybrid ensemble.
- It does not incorporate historical bookmaker odds or closing-line value.
- It does not fetch historical data and does not establish predictive accuracy.
- No real-data performance claim is valid until licensed historical data has
  been ingested, quality-audited, and evaluated over untouched chronological
  windows with sufficient sample sizes.
