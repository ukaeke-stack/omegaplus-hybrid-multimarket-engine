# Multi-market backtest report

This stage evaluates already-generated, frozen probability forecasts. It does not train models or generate predictions.

## Input CSV

The exact header is:

`model,match_id,market,outcome,probabilities_json`

Each row contains one model's forecast for one canonical fixture and market. `probabilities_json` is a JSON object whose class probabilities are finite, in [0, 1], and sum to one. Example:

```csv
model,match_id,market,outcome,probabilities_json
poisson,m-001,1x2,H,"{""H"":0.48,""D"":0.28,""A"":0.24}"
hybrid,m-001,1x2,H,"{""H"":0.51,""D"":0.27,""A"":0.22}"
```

Binary markets use two classes; the final class in the probability object is treated as the positive class for binary scoring. Keep class order identical for all rows within a market.

## Run

```bash
omegaplus-backtest-multimarket --forecasts data/frozen_forecasts.csv --output reports/multimarket-backtest.json
```

## Comparison safeguards

- Each model is scored only on the intersection of fixture IDs available for every model in that market.
- Markets with no common fixtures are reported as not comparable, not assigned invented scores.
- Binary markets report log loss, Brier score and reliability bins.
- Multiclass markets report log loss, multiclass Brier score and accuracy.
- Probability vectors, outcomes and duplicate model/fixture/market rows are validated.

## Limitations

This is a scoring/reporting layer, not a complete chronological backtest runner. The forecast file must come from a separately frozen, leakage-audited walk-forward process; timestamps and training-window provenance are not inferred here. It does not calculate odds returns, staking performance or profitability. Small samples and sparse calibration bins must not be interpreted as evidence of a durable edge.
