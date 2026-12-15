# Market-specific walk-forward evaluation (TRAINING-19)

`evaluate_market_walk_forward` evaluates frozen forecasts for exactly one catalogue market across non-overlapping chronological windows.

## Leakage and coverage controls

- Historical benchmark outcomes must have kicked off and become available strictly before each window starts.
- Forecasts must be generated no later than kickoff and have a model-fit cutoff strictly before the evaluation window.
- Match identifiers and kickoff timestamps must reconcile between forecast and outcome records.
- Probability keys must exactly match the market's declared outcomes and sum to one.
- Missing forecasts and late-fit forecasts are reported, not silently counted as correct or dropped from coverage.
- Minimum history and evaluation sample sizes are enforced independently per window.

## Metrics

Binary markets report Brier score, log loss, threshold metrics and fixed-bin expected calibration error. Categorical markets report multiclass Brier score, log loss and accuracy. Each window is compared with a historical outcome-frequency benchmark computed only from eligible prior results.

## Scope and limitations

Only `over_2_5` is currently research-enabled. Planned markets remain blocked by the catalogue. This evaluator does not fit models, train calibration mappings, establish source completeness, pool markets, or authorize activation or production. Calibration bins are descriptive; small bins must not be interpreted as strong evidence.
