# Market-isolated evaluation contract (TRAINING-18)

`evaluate_market_forecasts` scores one catalogue market per invocation. It resolves the exact market ID, rejects markets not enabled for research, validates the declared outcome vector, and writes a deterministic evidence fingerprint.

## Scoring rules

- Binary markets: Brier score and log loss for the declared two outcomes.
- Categorical markets: multiclass Brier score and log loss for the declared mutually exclusive outcomes.
- Event-set markets: rejected until an event-wise scoring contract is implemented. Overlapping selections must not be forced to sum to one.

Probability keys must exactly match the market catalogue and sum to one for binary/categorical contracts. Match IDs must be unique. Unknown outcomes, malformed probabilities, duplicate rows, and undersized samples fail closed.

## Current availability

At this stage, only `over_2_5` is marked research-enabled in the catalogue. Planned markets, including BTTS, 1X2 and double chance, cannot use this evaluator yet. The Poisson distribution module can calculate several probability families, but that does not make those markets research-enabled or validated.

## Boundaries

Each market receives its own evidence record and fingerprint; no cross-market pooling is allowed. This increment scores supplied forecasts only. It does not fit models, perform chronological/walk-forward evaluation, estimate calibration, compare candidates, or authorize promotion or production.
