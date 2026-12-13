# Market Evidence Readiness Gates

## Purpose

Assess each market independently and classify it as blocked, research-only, or
a candidate for controlled shadow evaluation. This is an evidence gate, not a
prediction model, betting recommendation, or production release switch.

## Required evidence per market

- Valid explicit market/outcome contract.
- Point-in-time feature and bookmaker-quote provenance.
- Reconciled source-backed settlement outcomes.
- Passed leakage checks and an independent chronological final test.
- Validation, final-test, rolling-origin and bookmaker-benchmark sample counts.
- Final-test log loss, Brier score and calibration error.
- Paired model-minus-bookmaker log-loss and Brier deltas.

Markets are not pooled together. A strong Over 2.5 result cannot qualify BTTS,
1X2, correct score or another market.

## Statuses

- blocked: at least one hard evidence assertion failed.
- research_only: hard gates passed, but configured sample, calibration or
  bookmaker-comparison criteria were not met.
- shadow_candidate: configured gates passed; human review and controlled
  shadow monitoring remain mandatory.
- No status grants production approval.

## Threshold policy

Defaults are configurable operational floors: 100 validation observations,
100 independent final-test observations, 3 rolling origins, and maximum
calibration error 0.05. These are not universal statistical guarantees and
must be justified against market variance, sample dependence and uncertainty
before operational use.

The evaluator trusts explicit caller-provided provenance and reconciliation
flags; it cannot independently prove those assertions. Do not use a market
assessment as evidence of profitability. Production approval requires separate
operational, risk, monitoring, rollback and governance controls.
