# Strict chronological multi-market backtest runner

The runner connects the existing rolling-origin forecast generator to the comparable multi-market scoring layer.

## Python API

```python
from omegaplus_engine.data.ingest import load_matches_csv
from omegaplus_engine.evaluation.chronological_backtest import (
    run_chronological_multimarket_backtest,
)

report = run_chronological_multimarket_backtest(
    history,
    frozen_test_fixtures,
    candidates={
        "poisson": {"model_name": "poisson"},
        "dc": {"model_name": "dixon_coles", "rho": -0.05},
        "hybrid": {
            "model_name": "hybrid",
            "rho": -0.05,
            "dixon_coles_weight": 0.5,
        },
    },
    markets=["1x2", "over_2_5", "btts"],
    availability_ledger=availability_rows,
    result_versions=canonical_score_snapshots,
    minimum_training_rows=30,
)
```

## Safety requirements

- Result availability evidence and exact result-version score snapshots are mandatory.
- Each fixture's training history is limited to results visible by that fixture's kickoff cutoff.
- Test candidate parameters must be frozen before the test period is evaluated.
- All model comparisons use common fixture IDs per market.
- The current supported markets are 1X2, Over 0.5/1.5/2.5/3.5/4.5, BTTS, and home/draw/away win binary markets.

## Important limitations

This runner does not create historical source evidence, verify provider clocks, or prove that candidate parameters were genuinely frozen before the test period. It does not tune parameters or calculate odds returns. Correct-score evaluation is intentionally excluded because the current model adapter exposes only a truncated top-score list, not a complete scoreline probability vector. A diagnostic report is not evidence of a profitable edge.
