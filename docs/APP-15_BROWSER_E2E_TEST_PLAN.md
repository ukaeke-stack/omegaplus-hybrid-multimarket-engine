# APP-15 — Browser-level application shell tests

## Scope

This increment adds browser-driven regression coverage for the existing APP-9 through APP-14 prototype flows. It does not connect a fixture provider, forecast service, authentication system, or production API.

## Covered journeys

1. Load the shell, navigate to Fixture Discovery, and verify the six illustrative records remain explicitly unverified.
2. Select a fixture, assign a market, prepare and download a research-only JSON export, then inspect its local history record.
3. Open Prediction Centre and verify readiness remains blocked while no forecast provider is configured.

The tests also fail if the prototype makes unexpected external or non-GET network requests during these journeys.

## Run locally

Requirements: Node.js 20+, Python 3, and Playwright's Chromium browser.

```bash
npm install --save-dev @playwright/test
npx playwright install chromium
npx playwright test
```

The Playwright configuration serves `app-prototype/` with Python's built-in static HTTP server on `127.0.0.1:4173`.

## Boundaries

- These tests exercise the browser UI; they do not verify real fixture accuracy or forecast quality.
- A passing test does not mean API-1 is approved or a production endpoint exists.
- Live fixture-provider and forecast-service integrations remain separate blockers.
- The test suite has been added to the repository; execution still requires installing Playwright and Chromium in a runner.
