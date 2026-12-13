# Evaluation metrics

The evaluation package scores forecasts after probabilities have been produced.
It does not fit expected-goals models, estimate Dixon-Coles rho, tune ensemble
weights, select markets, or access future outcomes.

## Binary markets

Use `binary_probability_metrics(outcomes, probabilities)` for markets such as
BTTS, Over/Under, double chance, and odd/even. It reports mean log loss, mean
Brier score, event prevalence, and equal-width calibration bins.

## Mutually exclusive markets

Use `multiclass_probability_metrics(outcomes, probability_rows, labels=...)`
for 1X2. It reports multiclass log loss, multiclass Brier score (sum of squared
class errors per fixture), and argmax accuracy. Each probability row must
contain exactly the declared classes and sum to one.

## Evaluation discipline

- Generate each forecast using information available strictly before kickoff.
- Keep parameter selection inside chronological training/validation windows.
- Use a final chronological test period once, after choices are frozen.
- Compare models on the same fixtures and report sample sizes.
- Do not interpret accuracy alone as probability quality.
- Market-implied comparisons require timestamped odds and removal of bookmaker
  margin; this module does not manufacture those baselines.

These metrics are measurement primitives, not evidence that any model is
accurate or profitable.
