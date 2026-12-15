# APP-26 Pre-match historical performance subset

APP-26 composes the APP-25 temporal audit with APP-22 settlement reconciliation and APP-23 descriptive reporting.

- Only records that pass temporal integrity and settlement reconciliation enter the pre-match-only performance report.
- Forecasts at or after kickoff, missing or unverified timing evidence, and invalid settlement records are excluded and counted separately.
- The APP-23 minimum sample threshold remains in force; metrics are suppressed below threshold.
- The original APP-23 historical report is unchanged. This is a separate, explicitly scoped pre-match subset.
- Timing source IDs and verified flags are supplied evidence; provider authenticity is not independently established.
- Metrics remain descriptive. No calibration, causality, model-superiority, future-performance or live accuracy claim is made.
- No live fixture provider, result feed, API or production service is connected.

Run: `node --test tests/app-prototype/*.test.js`
