# Hybrid multi-market ensemble

The first hybrid combines two transparent score-distribution components:
independent Poisson and Dixon-Coles. Both receive expected-goals rates from
the existing chronological, train-only, shrinkage estimator. Their market
probabilities and top-score probabilities are blended using an explicit
Dixon-Coles weight.

The default weight is a configuration value, not a learned parameter.
Likewise rho is not estimated by this component. Both must be selected using
training/validation data only, with a final untouched chronological test set.
The fixture-level API fits expected-goals rates using records strictly before
the supplied UTC cutoff.

This is an engineering integration milestone, not evidence of predictive
improvement. Compare each component and the blend using log loss, Brier score,
calibration, market-implied baselines and prospective shadow predictions.
