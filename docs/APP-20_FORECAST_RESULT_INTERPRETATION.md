# APP-20 — Forecast-result interpretation layer

## Delivered
- Added a pure presentation module that accepts only validated APP-18 job envelopes and APP-19 forecast result envelopes.
- Completed results render fixture/market cards with selected outcome, full outcome distribution and probability.
- Confidence is displayed as a separate score with its explicit basis; it is never substituted for probability. Missing confidence remains explicitly unavailable.
- Uncertainty level, explanation and optional interval are visible. Model/version/calibration, generation time, data-as-of time, source IDs/types/retrieval timestamps and warnings are preserved.
- Failed jobs show a stable error code and retryability without presenting a pick. Abstained jobs show a reason and explanation without a probability. Active jobs remain pending and show no result.
- Dynamic source/result text is HTML-escaped. Invalid job or result envelopes are rejected from presentation.
- Added responsive Prediction Centre result mount and a presentation-only bridge. It has no transport, polling, timer, or submission behavior.

## Automated verification
Run from repository root:

`node --test tests/app-prototype/*.test.js`

Coverage includes result rendering, probability/confidence separation, uncertainty, provenance, warnings, escaping, invalid-result rejection, failed/abstained/active/empty states, script integration order, mount wiring and responsive style hooks.

## Explicit non-goals and blockers
- Live forecast submission remains disabled.
- No endpoint, queue, worker, model inference, polling, authentication or production source provider was added.
- APP-18 and APP-19 remain provisional contracts pending API-1 approval and backend implementation.
- A presentation test does not prove forecast quality, source truth, calibration performance or prediction accuracy.
