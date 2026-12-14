# APP-20 — Forecast-result interpretation and rendering

## Objective
Turn validated asynchronous forecast observations into readable result cards without creating predictions, conflating probability with confidence, or hiding uncertainty and source provenance.

## Rendering behavior
- Active job states (`accepted`, `queued`, `processing`) show progress context only; no result card is shown before completion.
- A completed job is rendered only after both the APP-18 job-response validator and APP-19 forecast-result validator pass.
- Each fixture/market card lists the outcome probability distribution, selected outcome (only when supplied), and confidence indicator as distinct fields. Missing confidence is shown as unavailable; it is never copied from probability.
- Uncertainty level, explanation and optional interval are visible. Model/version, calibration status, generated time, data-as-of time, source IDs/types/retrieval times and warnings are also displayed.
- Failed jobs show a stable reason code and retryability. Abstained jobs show the abstention reason and optional explanation. Neither state displays fabricated probability or confidence values.
- Dynamic text is HTML-escaped. Invalid job/result envelopes fail closed and do not display forecast values.

## Integration
- Added `forecast-result-view.js` and loaded it with the existing pure APP-18/APP-19 contract validators.
- The app exposes `window.renderOmegaForecastObservation(job)` as a rendering handoff for a future approved provider adapter.
- No fixture feed, forecast API, authentication flow, polling, timer, live result or submission path is connected. The empty state remains the initial UI state.

## Tests
Run `node --test tests/app-prototype/*.test.js`. APP-20 tests cover completed-card rendering, probability/confidence separation, missing confidence, uncertainty, provenance, warnings, failed and abstained jobs, active states, malformed responses, HTML escaping and render-target integration.

The renderer is a presentation boundary only. Contract validation does not establish model accuracy, calibration quality, provenance truth or betting value.
