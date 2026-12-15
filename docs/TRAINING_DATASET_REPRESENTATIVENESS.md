# Training dataset representativeness audit

TRAINING-06 adds a read-only audit of observed sampling concentration and
cross-split distribution drift. It reports competition, team-appearance,
calendar-year, and Over/Under class distributions. Caller-supplied thresholds
gate top competition share, top team-appearance share, top calendar-year share,
competition-distribution total variation distance, and the cross-split Over
class-rate gap.

The policy is explicit; the module does not prescribe universal thresholds,
resample rows, rebalance classes, or modify the dataset. Distribution distance
is calculated only for competition categories present in the observed splits.

This is not a population representativeness certificate. There is no external
eligible-fixture population frame against which selection bias can be measured.
Team appearances are not adjusted for league size or scheduling, and calendar
year is not a competition-specific season. Country coverage remains unavailable
in the current materialized schema. Passing the audit does not authorize model
training, evaluation, forecasting, or deployment.
