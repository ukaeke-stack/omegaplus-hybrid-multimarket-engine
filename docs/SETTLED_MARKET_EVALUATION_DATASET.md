# Settled market evaluation dataset

This layer joins three independently sourced records using exact snapshot
identity: a leakage-safe forecast/quote link, a model probability distribution,
and a settled market outcome. The identity includes fixture, quote source,
bookmaker, market, period, line, quote phase and quoted timestamp; the model
forecast additionally binds to the archived forecast record ID.

The settlement adapter must provide a source-backed winning selection and
settlement timestamp. This module does not infer a winner from a score or
silently reinterpret a market contract. Quote selections and model probability
keys must match exactly.

## Supported settlement scope

Version 1 accepts ordinary mutually-exclusive win/loss markets with one
winning selection. It reports selection-level probability edge, proportional
de-vig fair probability, expected net return, and realized unit-stake return.
These are independent one-selection diagnostics, not a combined betting
strategy or portfolio P&L.

Pushes, voids, dead heats, half wins/losses, Asian quarter-lines, and markets
with non-binary payout structures are rejected. They require explicit
market-specific payout contracts before inclusion.

Coverage counts distinguish missing model probability snapshots, missing
settlement snapshots, and snapshots missing both. Unmatched records are not
filled or imputed. Proportional de-vig is a transparent baseline, not a claim
of true market probabilities. The dataset alone cannot establish source
authenticity, execution availability, or profitability.
