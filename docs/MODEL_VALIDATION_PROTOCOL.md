# Model validation protocol

## Current model scope

The first statistical baseline is an independent Poisson goal model. It accepts explicit home and away expected-goals rates and returns 1X2, Over 2.5, Under 2.5, and BTTS probabilities.

A train-only, shrinkage-based expected-goals estimator and versioned JSON model serialization are implemented. These are engineering components, not evidence of predictive skill. The expected-goals inputs and model still require validation on real, independently verified historical data.

## Required feature timing

Every predictor must carry an availability timestamp. A feature is eligible for a fixture only if it was available strictly before the fixture kickoff. Full-time scores, post-match statistics, final lineups, and any data published after kickoff are labels or excluded features, never pre-match predictors.

## Evaluation sequence

1. Freeze a versioned historical dataset and its source manifest.
2. Resolve duplicate fixture groups and all conflicting results before training.
3. Sort by kickoff time and split chronologically; never randomly mix future fixtures into training.
4. Fit any rate-estimation parameters on the training period only.
5. Tune only on the validation period.
6. Report final test results once, with fixture count and date coverage.
7. Compare against simple competition-average and market-implied baselines.
8. For binary markets, report log loss, Brier score, calibration bins and expected calibration error, plus precision/recall at a threshold fixed on validation data.
9. For multiclass markets, report log loss, multiclass Brier score and accuracy. Report ROC-AUC only where the class definition and sample support make it meaningful.
10. Segment results by competition, season, and market; show uncertainty intervals where sample size permits.
11. Run prospective shadow predictions before deployment.

## Metric implementation

The validation.metrics module provides dependency-free binary and multiclass probability metrics. It validates probability ranges and class-vector sums, reports sample sizes, and makes undefined precision/recall explicit as null. Calibration bins are descriptive diagnostics, not a replacement for reliability plots or uncertainty intervals. Thresholds must be selected using validation data and frozen before the test period.

## Promotion gates

No probability is described as reliable, profitable, or proven until the model beats relevant baselines on an untouched chronological test set and remains calibrated in prospective tracking. Betting return claims additionally require timestamped odds, settlement rules, and realistic price/availability assumptions.
