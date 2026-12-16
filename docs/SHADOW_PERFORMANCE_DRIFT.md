# Shadow performance drift diagnostics

`ShadowPerformanceDriftAnalyzer` compares two explicit, chronological,
non-overlapping kickoff windows for one frozen candidate cohort. It reports:

- Forecast and settled sample counts, plus settlement coverage per window.
- Mean predicted probability and observed outcome rate.
- Brier score, log loss, expected calibration error and maximum calibration error.
- Recent-minus-baseline metric changes.
- Deterministic bootstrap 95% intervals for Brier-score and log-loss changes.
- A cohort fingerprint and report fingerprint for reproducibility.

The analyzer requires a minimum settled sample count in each window. Thresholds
for probability-distribution and outcome-rate shifts are explicit inputs.
Signals are descriptive diagnostics, not causal proof. They do not
automatically disable, promote, or roll back strategies. Sparse windows are
rejected rather than assigned confident drift labels.

The report depends on the immutable shadow forecast and settlement ledger. It
does not acquire results, validate provider truth, or replace authenticated
result reconciliation.
