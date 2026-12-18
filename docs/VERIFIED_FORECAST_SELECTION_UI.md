# Verified forecast selection workspace

The browser application now loads `selection-slip-ui.js` alongside the JPEG exporter. The Multi-Match Builder contains a dedicated verified-forecast slip panel with removal, count, combined-odds display when every selection carries odds, and JPEG export.

## Renderer integration contract

A real forecast-result renderer must explicitly call:

```js
window.OmegaPlusSelectionSlip.addVerifiedForecast({
  source_status: "verified",
  forecast_id: "...",
  fixture_id: "...",
  home_team: "...",
  away_team: "...",
  competition: "...",
  market_label: "...",
  selection: "...",
  kickoff_at: "2030-01-01T18:00:00Z",
  valid_until: "2030-01-01T17:30:00Z",
  decimal_odds: 1.85 // optional; must be a number greater than 1
});
```

The example values are schema placeholders, not fixtures or recommendations. The renderer must map these fields from the actual validated forecast-result contract and must not set `source_status: "verified"` merely because a fixture exists. Verification status must come from the trusted forecast/result validation path.

The UI rejects unverified records, missing identifiers, invalid timestamps, started fixtures, expired forecasts, duplicate forecasts, duplicate fixtures, invalid odds, and more than 40 selections. The exporter performs its own validation again at export time.

## Current integration boundary

- The slip UI and JPEG exporter are loaded by the browser app.
- The public adapter is `window.OmegaPlusSelectionSlip.addVerifiedForecast(record)`.
- The current forecast-result renderer has not yet been connected to this adapter. Until that mapping is implemented, the panel remains empty and cannot manufacture selections.
- This is a forecast slip/export feature only. It does not generate SportyBet booking codes or place wagers.
- No sample fixture data is accepted as a verified forecast.
