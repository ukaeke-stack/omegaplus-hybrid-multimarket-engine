# Validation-only parameter selection

`select_validation_candidate` compares already-generated validation forecasts
for one binary market. Every candidate must use the exact same validation
fixtures in the same order. Candidates are ranked by log loss or Brier score;
lower is better. It returns candidate-level metrics and explicitly records that
no final test period was evaluated.

The helper does not fit models or generate forecasts. Build a candidate grid
(e.g. Dixon-Coles rho values and hybrid blend weights), generate each candidate's
predictions using the leakage-safe walk-forward runner on the validation window,
then pass those forecasts to this selector. Freeze the winning configuration
before generating any final-test predictions.

The selector accepts no test-set argument, but software cannot prevent a caller
from mislabelling test forecasts as validation data. Keep period provenance in
the experiment runner and record immutable fixture IDs and date boundaries.

Supported binary targets: full-time totals Over 0.5–4.5, BTTS, home win, draw,
and away win. Multiclass 1X2 tuning and market-odds benchmarks remain separate
work. Do not infer an edge from a small validation sample; report sample size,
proper scores and calibration, and reserve the final chronological period for
one frozen evaluation.
