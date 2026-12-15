# Market-specific feature relevance evidence (TRAINING-11)

TRAINING-11 adds a read-only descriptive association report for binary market
targets. The input is a training-row sequence only; validation and test
partitions are not accepted by the function.

## Input contract

Each row contains a unique `row_id`, numeric/null `features`, and a
`targets` mapping from exact market catalogue identifiers to binary values
(0, 1, or null). Unknown market IDs fail closed. Current multi-class and
event-set markets are not coerced into binary targets.

## Method

For each requested market independently, the audit:
- Counts labelled rows and both target classes.
- Computes pairwise-complete point-biserial association for each numeric feature.
- Enforces minimum feature sample and per-class support.
- Ranks features by absolute association with deterministic tie-breaking.
- Reports features with insufficient evidence rather than assigning them a score.

A feature may rank differently across markets. This is expected: total-goal,
BTTS, and match-result targets describe different events and must not share
one universal feature ranking. The report is descriptive only; association
does not establish causation, calibration, incremental value, or out-of-sample
predictive performance.

## Leakage and authorization boundary

Only training rows enter the calculations. No held-out test data, validation
data, model fitting, automatic feature selection, or forecasting is performed.
The result is evidence for human review, not a production feature whitelist.
Use a separate chronological validation process to test stability and
incremental value; preserve the test partition for final evaluation only.

The current implementation supports binary market targets only. Categorical
and event-set markets require explicitly defined target encoding and settlement
semantics before a valid relevance statistic can be computed.
