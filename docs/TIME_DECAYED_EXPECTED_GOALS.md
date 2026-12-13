# Time-decayed expected-goals estimator

The optional time-decayed estimator is a separate model implementation from the
existing unweighted venue-split baseline.

## Weighting

For a historical fixture with kickoff time (t_i), fit cutoff (T), and
half-life (h) days, its weight is:

[
w_i = 2^{-((T-t_i)/86400)/h}
]

A result exactly one half-life old receives half the weight of a result at the
cutoff. The weight is anchored to the supplied fit cutoff, never the current
clock. This makes repeated fits against the same point-in-time dataset
reproducible.

Only fixtures kicked off before the fit cutoff whose result retrieval timestamp
is also strictly before that cutoff are eligible. The baseline estimator's
input validation is reused before weighted aggregation.

## Diagnostics

Predictions include the configured half-life, number of eligible fixtures,
and Kish effective sample size:

[
n_{eff} = \frac{(\sum_i w_i)^2}{\sum_i w_i^2}
]

Effective sample size is not the number of fixtures and should be used when
interpreting the amount of information retained after weighting.

## Important limitations

- The 180-day default is an initial configurable setting, not a tuned optimum.
- No claim is made that time decay improves accuracy.
- Half-life selection must be performed inside training/validation data, never
  selected using the final test period.
- Compare this model with the unweighted estimator and simple competition
  baselines using identical rolling-origin windows and data availability rules.
- The current time-decayed model is not yet included in the versioned JSON model
  serialization contract.
- The estimator currently uses historical goals and venue splits only; it does
  not account for lineups, injuries, transfers, tactical changes, or odds.

Promotion requires repeatable multi-season out-of-sample improvement in proper
scoring rules and stable calibration across competitions, not merely a better
single-season accuracy figure.
