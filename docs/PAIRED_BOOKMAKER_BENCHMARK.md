# Paired Bookmaker Benchmark

## Purpose

Compare OMEGAPLUS model probabilities with a proportional de-vig bookmaker
baseline using the same settled fixtures, labels and market contract. This is
a proper-scoring-rule benchmark, not a hit-rate-only comparison.

## Method

For each complete bookmaker snapshot, raw implied probability is 1 / decimal
odds. Fair probability is the raw implied probability divided by the sum across
all outcomes. This proportional normalization is a benchmark convention, not
a guaranteed recovery of true probabilities.

Both distributions are scored against identical outcomes using multiclass
log loss, multiclass Brier score and accuracy. The report returns model minus
bookmaker deltas. Negative log-loss and Brier deltas favour the model; positive
accuracy deltas favour the model.

## Release restrictions

The evaluator cannot verify complete catalogue coverage or point-in-time
provenance. Upstream data must establish that each quote set is complete,
belongs to the declared market contract, and was available at forecast time.
Closing odds must not be substituted for decision-time prices.

A better score does not establish profitability. Profit claims require
independent chronological evaluation, executable prices, settlement and
void/push rules, commission, limits, stake sizing and uncertainty analysis.
