# Over 2.5 research quality gate

This gate consumes the existing availability-aware rolling-origin evaluation
report. It does not fit models, generate forecasts, or change model lifecycle.

## Fail-closed requirements

- The report must identify the `over_2_5_goals` target.
- At least three ordered, non-overlapping chronological windows are required
  by default.
- Each window must be fully scored, have zero missing forecasts and zero
  forecasts with a late fit cutoff, and contain at least 100 scored fixtures.
- The complete evaluation must contain at least 500 scored fixtures.
- The candidate must beat the evaluator's availability-safe historical
  base-rate comparator on both Brier score and log loss in every window.
- The sample-weighted aggregate Brier improvement must be at least 0.005.
- Candidate model and verified dataset SHA-256 digests are mandatory.

All thresholds are explicit function arguments and should be frozen in a
versioned policy before an experiment is run. The defaults are conservative
engineering gates, not statistically validated universal thresholds. A
passing result does not prove calibration, profitability, or future
performance; uncertainty intervals, competition/season segmentation,
market-implied benchmarks and prospective shadow tracking remain necessary.

## Lifecycle boundary

The returned evidence has `research_quality_gate_passed` as its only pass
signal. It always records `lifecycle_status=research_only`,
`promotion_eligible=false`, and `deployment_authorized=false`. Human review
and the existing append-only experiment registry lifecycle remain separate.
This module cannot approve, deploy, roll back, activate a provider, or place a
wager.

The evidence digest is a deterministic integrity fingerprint, not a digital
signature, trusted timestamp, or WORM storage guarantee. Store the returned
report in the existing immutable experiment evidence registry for durable
audit history.
