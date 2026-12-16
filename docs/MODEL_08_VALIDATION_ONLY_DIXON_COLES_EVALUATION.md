# MODEL-08 — Validation-only Dixon–Coles evaluation

## Scope
MODEL-08 scores the fitted MODEL-07 rho on a disjoint chronological validation partition for the only research-enabled market, Over 2.5 goals.

## Comparison
For each validation match, the same point-in-time home/away expected-goals rates are passed to:
- Candidate: Dixon–Coles with the rho fitted in MODEL-07.
- Baseline: independent Poisson with rho = 0.

This deliberately isolates the incremental low-score correction. It is not a comparison against a bookmaker or market-implied probability, and it does not establish that the underlying expected-goals rate model is competitive.

## Controls
- Validation kickoffs must be on or after the training fit cutoff.
- Validation IDs must be unique and disjoint from caller-supplied training IDs.
- Each expected-goals rate row must carry source, licence, evidence reference and an availability timestamp strictly before kickoff.
- A minimum sample threshold is enforced.
- The final test partition is not accepted by the API.
- Output is validation-only and cannot authorize promotion, forecasting or production.

## Metrics
The evaluator reports paired Brier score and log loss for candidate and rho=0 baseline, score reductions (positive is better), and descriptive reliability bins.

## Limitations
No real-world validation run is claimed by this code change. Synthetic fixtures in unit tests verify implementation behavior only. Formal uncertainty intervals, robust calibration tests, bookmaker benchmarks, and untouched final-test evaluation remain future requirements.
