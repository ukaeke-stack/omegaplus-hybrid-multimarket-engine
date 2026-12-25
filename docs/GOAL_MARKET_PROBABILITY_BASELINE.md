# Coherent goal-market probability baseline

## Scope

`goal_market_probabilities` derives full-time 1X2, draw-no-bet, BTTS, match totals, home/away team totals and ranked correct-score probabilities from one joint score distribution. It accepts upstream home and away expected-goal rates; it does not estimate those rates, ingest live data, or create approved production predictions.

## Model modes

- Default `dixon_coles_rho=0.0`: independent-Poisson baseline, preserving the original output.
- Non-zero `dixon_coles_rho`: applies the Dixon-Coles low-score correction to 0-0, 0-1, 1-0 and 1-1 score probabilities. The conventional correction factors are (1-\lambda\mu\rho), (1+\lambda\rho), (1+\mu\rho), and (1-\rho), respectively.
- The parameter is rejected if non-finite or if any correction factor becomes negative.

All market outputs are marginalized from the same adjusted joint score grid. Consequently, the model does not independently patch BTTS or totals after computing 1X2. The truncated grid's covered probability mass and Poisson tail estimates are exposed in diagnostics.

## Numerical controls

- Supports zero-goal rates.
- Rejects non-finite, negative and implausibly large expected-goal rates.
- Uses an adaptive Poisson mass cutoff and reports omitted tail mass.
- Does not fabricate draw-no-bet probabilities when both teams have zero expected goals.

## Limitations and governance

Dixon-Coles adjusts low-score dependence; it does not resolve team-strength uncertainty, red-card/game-state effects, over-dispersion or competition-specific differences. The rho parameter must be estimated only on training data inside each chronological fold. Do not select a global rho using the evaluation period, and do not promote either mode based on training fit alone.

The model is a research baseline. Production approval requires out-of-sample chronological comparisons, calibration analysis, market-specific settlement verification and benchmark evidence. Half-time, corners and cards need separate time-window or event-count models and governed target data.
