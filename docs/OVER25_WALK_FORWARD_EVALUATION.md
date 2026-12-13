# Over 2.5 rolling-origin evaluation

The `validation.walk_forward.evaluate_over25_walk_forward` function evaluates
persisted Over 2.5 forecasts against an availability-aware historical base rate.

## Input contract

- Each outcome records kickoff, final binary label and when that result became
  available to the data pipeline.
- Each forecast records its probability, generation time and model-fit cutoff.
- Evaluation windows are explicit, ordered, non-overlapping UTC intervals.

Forecasts generated after kickoff are rejected. A forecast is scored only when
its model-fit cutoff is strictly before the evaluation window start. For each
window, the baseline rate uses only earlier fixtures whose results were
available strictly before that window began. Late-arriving historical results
cannot inflate the baseline.

## Coverage and metrics

The report includes historical baseline count, evaluation count, scored
forecasts, missing forecasts and forecasts excluded for a late fit cutoff.
Windows below configured minimum history or evaluation sample sizes are
labelled insufficient and are not assigned comparative scores. Scored windows
report log loss, Brier score, calibration error and threshold metrics for both
the model and base-rate comparator.

## Limits

This evaluator scores frozen forecasts; it does not fit a model, generate
forecasts, prove that features were point-in-time correct, or establish data
licensing/completeness. Forecast provenance must be retained by the upstream
pipeline. A lower Brier score on one small window is not proof of durable
predictive advantage. Report window-level sample sizes and results rather than
hiding them in a pooled headline.
