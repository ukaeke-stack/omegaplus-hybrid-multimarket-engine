# Market Forecast Orchestration

## Scope

The orchestration adapter turns an existing point-in-time predictor result into
a per-fixture, per-market forecast bundle. It does not fit a new model. It can
consume the hybrid score-distribution model's market probability output.

## Per-market contract

Each market is declared as outcome label to predictor probability key. The
contract must describe mutually exclusive, exhaustive outcomes whose
probabilities sum to one. Thus 1X2 and binary goal totals can be represented;
overlapping double-chance selections cannot be treated as one categorical
distribution. Top-N correct scores are not a complete scoreline distribution
and are not converted into a normalized correct-score market.

A separate calibrator may be supplied for each market. Calibration output is
validated and retained alongside raw probabilities.

## Readiness gate

A market is emitted only when its independent readiness report says
shadow_candidate and production_approved is explicitly false. Blocked,
research-only and missing-report markets are withheld. This module never
approves production release.

## Provenance boundary

Fixture ID, predictor metadata, readiness report and market contracts are
caller-supplied. The adapter validates shape and probability arithmetic but
cannot independently prove fixture identity, source provenance, historical
availability or readiness evidence. It does not invent forecasts for market
keys missing from predictor output.
