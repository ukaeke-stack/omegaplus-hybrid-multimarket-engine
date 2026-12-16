# MODEL-09 — Calibration, reliability and uncertainty diagnostics

## Scope
MODEL-09 consumes the MODEL-08 validation-only scored-row artifact for the sole research-enabled market, Over 2.5 goals. It does not train or refit a model and does not accept training, validation, or test source rows independently.

## Diagnostics
- Equal-width reliability bins over candidate probabilities.
- Per-bin sample count, mean predicted probability and observed Over 2.5 frequency.
- Wilson score 95% interval for each bin's observed frequency.
- Expected calibration error (ECE), weighted by bin sample size.
- Maximum calibration error (MCE).

## Interpretation
ECE/MCE and reliability bins are descriptive and depend on binning and sample composition. Wilson intervals quantify uncertainty in each bin's observed event frequency; they do not quantify parameter uncertainty or prove calibration. Small bins will naturally have wide intervals.

## Governance
The function accepts only a MODEL-08 artifact marked validation-only, Over 2.5, with explicit false promotion/test-access flags. Output explicitly keeps promotion, forecasting and production authorization false. No untouched test partition is read.

## Limitations and next evidence
This change provides no formal calibration hypothesis test, bootstrap confidence intervals for paired score differences, bookmaker benchmark, or real-world evaluation. Synthetic tests verify implementation only. A sufficiently large, licensed, chronologically held-out dataset and independent review remain necessary before any promotion decision.
