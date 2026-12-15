# APP-24 — Paired benchmark comparison safeguards

## Scope
- Compares model name/version pairs only within the same market and exact shared fixture/actual-outcome cohort.
- Reconciles every record through APP-22 before use; invalid, unresolved, non-settled and duplicate settlement evidence is excluded.
- Uses paired per-event Brier-score differences (model A minus model B) and a deterministic percentile bootstrap interval.
- Default minimum paired sample is 30. Below threshold, comparison metrics and intervals are suppressed.

## Interpretation
- Lower Brier score is better. A negative A-minus-B difference means A had lower mean Brier loss in this paired sample.
- The interval is descriptive uncertainty, not a hypothesis test. No statistical-significance, causal, predictive, or model-superiority claim is permitted.
- Different markets and unpaired samples are never compared. Models with incomplete overlap are compared only on their exact shared cohort.
- Bootstrap resampling is deterministic for a given market/model pair and input cohort.

## Limits
This module does not retrieve results, authenticate sources, verify kickoff timing, assess pre-match integrity, calculate calibration, or establish production performance. A minimum sample threshold does not itself prove statistical reliability.
