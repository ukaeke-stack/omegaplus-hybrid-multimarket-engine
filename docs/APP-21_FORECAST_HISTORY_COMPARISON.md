# APP-21 — Forecast-result history and comparison

## Scope
APP-21 records validated asynchronous job observations in a browser-tab session and compares the two latest completed snapshots for a request. It is not a server archive, model evaluation, calibration study, or prediction generator.

## History rules
- Accepts only APP-18-valid job envelopes. Completed jobs must also pass APP-19 forecast-result validation and have matching request IDs.
- Stores the original job response as an immutable JSON snapshot with a local record timestamp and deterministic observation identity.
- Enforces job identity and allowed state transitions. Repeated identical observations are idempotent; conflicting reuse of an observation identity is rejected.
- Records accepted, queued, processing, completed, failed and abstained states. Failed and abstained outcomes remain visible as outcomes, not converted to predictions.
- Uses browser session storage only when an adapter is explicitly supplied. Storage errors retain readable in-memory records for the current page lifetime; there is no account sync or server persistence.

## Comparison rules
- Compares only the two most recently recorded completed snapshots sharing the requested ID.
- Reports model name/version and calibration-status changes, data-as-of timestamps, fixture/market additions/removals, selected-outcome changes, uncertainty changes, and matching outcome probability deltas.
- Confidence deltas are reported only when both snapshots include confidence. Probability deltas are reported only for outcome keys present in both snapshots. Missing or unmatched values are marked not comparable; no values are inferred, normalized or filled.
- The history is an observation ledger, not proof that a model improved. Probability movement alone does not establish accuracy or calibration.

## Integration
- Added `forecast-history.js`, unit tests and a Forecast History screen.
- The browser stores only validated job observations. A provider adapter may explicitly call `window.recordOmegaForecastObservation(job)` after receiving a real response; this handoff does not submit, fetch, poll or synthesize data.
- No live service, polling, background refresh, API endpoint or production data source is connected.

## Verification
Run `node --test tests/app-prototype/*.test.js`. Tests cover validation, state transitions, idempotency, persistence fallback, failure/abstention tracking, model/result comparison and missing-value handling.
