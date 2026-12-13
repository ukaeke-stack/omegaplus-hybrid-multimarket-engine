# Independent Poisson multi-market baseline

`poisson_multimarket_probabilities` converts home and away expected-goals
rates into full-time probabilities for 1X2, three separate double-chance
markets, BTTS, match totals, team totals, odd/even goals and ranked exact
scorelines.

The implementation uses independent Poisson goal counts. It normalizes the
finite numerical goal distributions before constructing the score matrix so
market probabilities are internally coherent. This is a mathematical
baseline, not a fitted specialist model. It does not account for low-score
correlation, red cards, lineups, injuries, match state or market prices.

No performance claim is made. It must be evaluated against competition-average
and market-implied baselines on chronological out-of-sample fixtures before
being considered for production use.
