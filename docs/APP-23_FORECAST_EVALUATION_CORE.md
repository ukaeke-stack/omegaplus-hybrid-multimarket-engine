# APP-23 — Forecast evaluation core

## Implemented boundary
- Validates an actual outcome only when the fixture is marked final and carries a source ID, permitted source type (fixture provider or explicitly manual), retrieval timestamp and verification timestamp.
- Evaluates only an exact fixture + market + outcome-key match against a previously validated forecast result. Unknown/missing mappings fail closed.
- Persisting an evaluation snapshots forecast probabilities/model/version and final-outcome evidence, so later model or feed changes cannot rewrite historical scores.
- Computes multiclass Brier score, log loss, most-likely-outcome accuracy and selected-outcome correctness. Metrics are descriptive; no confidence calibration claim is made.
- Empty summaries return null metrics, not fabricated zero accuracy. Aggregates are computed only over records actually supplied.
- Append-only evaluation ledger supports idempotent inserts, retrieval, filtering and corruption detection.

## Explicit exclusions
- No fixture/result provider is connected. No actual result is fetched or invented.
- No evaluation is generated automatically from a scheduled or in-progress fixture.
- No settlement, ROI, bookmaker profit, calibration curve or model ranking is claimed.
- The memory adapter is a prototype seam, not production persistence or a cross-user database.

## Verification
Run `node --test tests/app-prototype/forecast-evaluation.test.js` and the full prototype CI workflow.
