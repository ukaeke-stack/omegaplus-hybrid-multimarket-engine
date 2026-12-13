# Leakage-safe forecast-to-quote linkage

This adapter links archived pre-match forecasts to exact bookmaker quote
snapshots that were available by the forecast generation timestamp.

Eligibility requires both `quoted_at_utc <= forecast_generated_at_utc` and
`retrieved_at_utc <= forecast_generated_at_utc`. The second condition matters:
a historical quote imported days later is not evidence that the quote was
available to the forecasting process at decision time.

The adapter requires the caller to provide the exact expected selection set
for the market. It accepts only complete snapshots with all selections at one
quoted timestamp and never combines outcomes from different timestamps.
Incomplete books are omitted. It selects the latest complete eligible
snapshot per source, bookmaker, market, period, line and phase.

This is a temporal linkage primitive, not a full evaluation pipeline. It does
not authenticate provider timestamps, prove executable prices, derive market
settlement, or calculate profitability. Market-specific expected selection
contracts must be maintained separately; correct-score and line markets have
different outcome/line semantics.
