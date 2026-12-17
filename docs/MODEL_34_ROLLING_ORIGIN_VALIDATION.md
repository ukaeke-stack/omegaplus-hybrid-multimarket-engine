# MODEL-34 — Rolling-origin temporal validation

## Scope

Adds a separate research evaluator for Over 2.5 full-time-goals forecasts. It reports paired Brier score improvement for predeclared chronological, non-overlapping evaluation windows and an overall fixture-weighted result.

## Temporal controls

- Requires a verified MODEL-26 holdout manifest with the full-time-goals label schema.
- Requires exact prediction-to-fixture coverage and rejects duplicate or extra fixtures.
- Requires each forecast's supplied generation timestamp to precede its fixture kickoff.
- Requires ordered, non-overlapping windows that cover the complete holdout manifest window.
- Requires a minimum fixture count in every window and a minimum number of windows.
- Reports per-window baseline/candidate Brier scores, improvement, and whether the candidate improved.

## Interpretation

The evaluator is descriptive. It does not calculate a pooled p-value, confidence interval, or multiplicity-adjusted significance test. The aggregate improvement is fixture-weighted, so larger windows contribute more.

A candidate improving in every window is useful evidence of temporal consistency under the supplied data and window design, but is not proof of future performance or model superiority.

## Limitations

Forecast timestamps are caller-supplied and are not cryptographically tied to immutable prediction artifacts. This module does not prove that features, model weights, preprocessing, or training labels were available before each forecast origin. Training/holdout provenance, data rights, provider authenticity, label truth, completeness, and representativeness remain separate obligations.

Windows must be defined before outcome inspection. Post-hoc window selection can bias results. The method does not solve team/competition dependence, concept drift beyond the selected windows, changing competition composition, or multiple comparisons.

## Safety boundary

Research-only. No model fitting, champion selection, forecasting activation, or production deployment is performed or authorized. Synthetic tests validate software behavior only.
