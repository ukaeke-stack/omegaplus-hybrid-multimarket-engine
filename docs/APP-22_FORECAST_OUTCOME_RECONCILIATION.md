# APP-22 — Forecast outcome reconciliation and evaluation

## Contract
- A settlement is keyed to a forecast `result_id`, `fixture_id`, and `market_key`; a settled record also requires an explicit actual outcome, timestamp, verified flag, and at least one source record.
- Non-settled states are `void`, `postponed`, `abandoned`, and `unverified`. They must be marked unverified and cannot carry an actual outcome or settlement timestamp.
- Reconciliation rejects mismatched result, fixture, market, or outcome identities. Only verified settled records are eligible for metrics.

## Metrics
- Multiclass Brier score is the mean squared error across the market's outcome classes for each reconciled event; the report averages event scores.
- Log loss is `-ln(p(actual outcome))`. A zero-probability actual outcome is recorded as an infinite-loss event; it is never hidden by probability clipping.
- Selected-outcome accuracy is computed only when the original forecast supplied a selected outcome; its denominator is reported separately.
- Aggregate reports expose eligible sample size and excluded count. No metrics are emitted for an empty eligible sample.
- Calibration bins are deliberately withheld. A sample-size threshold, binning policy, and reliability method have not been approved. Probability scores alone are not a calibration claim.

## Limits
This module accepts supplied evidence and forecast snapshots. It does not fetch results, decide whether a source is trustworthy, scrape providers, settle bets, update historical records, or claim any real-world OMEGAPLUS accuracy. Source verification remains an upstream responsibility. Evaluation is deterministic and intended for controlled test fixtures until verified production evidence is integrated.
