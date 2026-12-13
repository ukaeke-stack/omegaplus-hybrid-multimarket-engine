# Leakage-safe walk-forward forecast generation

`generate_walk_forward_forecasts` provides the chronological forecast-generation
layer used before scoring predictions with the evaluation metrics module.

## Leakage controls

- Each target fixture is predicted using records with kickoff strictly earlier
  than its kickoff.
- Fixtures sharing an identical kickoff timestamp cannot train predictions for
  one another, regardless of their ordering in the input.
- The predictor receives a `FixtureContext` containing only pre-match identity
  fields. The target score and settled labels are not exposed until after the
  predictor returns.
- Input records require unique match IDs and timezone-aware kickoffs.
- Insufficient history fails closed rather than silently producing a forecast.

## Example

The caller supplies a predictor that fits its model from the provided history:

```python
from omegaplus_engine.evaluation.walk_forward import generate_walk_forward_forecasts

forecasts = generate_walk_forward_forecasts(
    historical_records,
    evaluation_fixtures,
    predictor=my_pre_match_predictor,
    minimum_training_rows=100,
)
```

The callback signature is `(prior_history, fixture_context) -> probability_mapping`.
Use the resulting probability mappings with `binary_probability_metrics` or
`multiclass_probability_metrics` after forecasts are generated.

## Scope and limitations

This layer does not choose train/validation/test date boundaries, tune rho or
ensemble weights, fit a particular model, or create bookmaker baselines. Those
decisions must be made in a separate chronological protocol. In particular,
tuning must not use the final test period. The module is an evaluation
infrastructure component, not evidence of model accuracy or profitability.
