# Competition/season-stratified market evaluation (TRAINING-20)

`evaluate_market_by_competition_season` partitions outcome and forecast evidence by the explicit pair `competition_id` + `season_id` and calls the TRAINING-19 chronological evaluator independently for each group.

## Controls

- One catalogue market per invocation; no cross-market pooling.
- Competition and season identifiers are required, non-empty, and attached to outcomes. Forecasts inherit their grouping only through a validated match identifier.
- Duplicate outcome or forecast identifiers and forecasts with no matching outcome are rejected.
- Each group receives its own historical-frequency baseline and walk-forward windows.
- Minimum history and scored-forecast thresholds apply independently to each group. Small groups remain visible with insufficient statuses; they are not silently merged into larger groups.
- Grouping fields are descriptive evaluation strata, not model features or training signals.

## Interpretation

The report counts only records supplied to the evaluator. It does not establish that a competition-season is complete, representative, or rights-cleared. Compare groups only when their sample sizes, source quality, and evaluation windows are adequate. This report cannot authorize model promotion, market activation, or production use.

Only `over_2_5` is currently research-enabled.
