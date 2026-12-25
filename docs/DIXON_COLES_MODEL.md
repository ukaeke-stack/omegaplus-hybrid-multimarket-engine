# Dixon-Coles low-score adjustment

The Dixon-Coles component starts from independent Poisson home/away goal
probabilities and applies the standard tau correction to exactly four
scorelines: 0-0, 0-1, 1-0 and 1-1. All markets are derived from the same
adjusted joint score matrix.

The implementation rejects parameter values that make any adjusted
low-score probability negative, then normalizes the finite score matrix to
account for numerical truncation. With rho=0, the result reduces to the
independent-Poisson baseline (within floating-point tolerance).

This is a statistical model component, not a trained or validated model.
The rho parameter must be estimated on training data only and selected using
chronological validation. No default rho should be interpreted as learned.
Before production use, compare log loss, Brier score, calibration and market
performance against independent Poisson, competition priors and market-implied
baselines on untouched future fixtures.
