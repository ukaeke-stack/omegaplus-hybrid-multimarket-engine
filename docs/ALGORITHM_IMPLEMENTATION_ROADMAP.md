# OMEGAPLUS Algorithm Implementation Roadmap

## Priority

Algorithm implementation is a dedicated engineering priority. This roadmap tracks actual code, tests, reproducible evaluation evidence, and release gates. A library dependency, placeholder adapter, design note, or synthetic test does not count as a trained or validated model.

## Non-negotiable evidence rules

- Historical training requires a frozen, licensed, independently verified dataset with stable fixture/team identities, precise kickoff timestamps, and separately evidenced result-availability timestamps.
- Features must have availability timestamps strictly before each forecast cutoff.
- Use chronological train/validation/test partitions and rolling-origin evaluation. Keep the final test period untouched until model selection is frozen.
- Compare every candidate against simple prevalence/competition priors and relevant market-implied baselines where reliable odds exist.
- Report sample size, coverage, log loss, Brier score, calibration, uncertainty intervals, segment stability, and failure cases.
- Synthetic data is permitted for unit tests only; it must never support historical performance or deployment claims.
- No autonomous wagering or bet placement. Model promotion is allowed only through documented quality gates and rollback controls.

## Implementation sequence

### Section A — Complete statistical foundations

- [ ] Audit the existing independent Poisson and Dixon–Coles implementations and their tests.
- [ ] Implement train-only expected-goals parameter estimation with shrinkage and reproducible serialization.
- [ ] Implement train-only estimation of Dixon–Coles rho; tune only on chronological validation data.
- [ ] Add rolling-origin fitting and evaluation adapters for Poisson and Dixon–Coles.
- [ ] Compare against competition-prior baselines using proper scoring rules.
- [ ] Keep both models marked research-only until real-data evidence passes the gates.

### Section B — Gradient-boosted specialist models

- [ ] Add an XGBoost specialist adapter.
- [ ] Add a LightGBM specialist adapter.
- [ ] Add a CatBoost specialist adapter.
- [ ] Keep dependencies optional and version-pinned; fail clearly when an optional backend is unavailable.
- [ ] Use identical eligible folds/features for fair comparison and tune only within validation folds.

### Section C — Dynamic and Bayesian models

- [ ] Implement Bayesian hierarchical team/competition effects with uncertainty estimates.
- [ ] Implement dynamic Elo ratings with strictly pre-match update timing.
- [ ] Validate rating updates against delayed results and competition/team changes.

### Section D — Match-state and simulation models

- [ ] Implement Hidden Markov match/team-state modelling only where timestamped state observations support it.
- [ ] Implement Monte Carlo simulation from validated parameter distributions.
- [ ] Verify probability coherence, reproducibility under fixed seeds, and simulation convergence.

### Section E — Market-specific hybrid ensembles

- [ ] Maintain a central market catalogue and separate target definitions.
- [ ] Build market-specific ensembles; do not assume one global set of model weights works for every market.
- [ ] Fit ensemble weights using validation data only.
- [ ] Compare ensemble predictions with every constituent model and relevant baselines.
- [ ] Calibrate each market independently and preserve calibration uncertainty.

### Section F — Prospective validation and controlled release

- [ ] Persist immutable, timestamped pre-match forecasts and model/feature/dataset versions.
- [ ] Collect independently verified outcomes and result-availability evidence.
- [ ] Run prospective shadow evaluation and monitor drift, missingness, calibration, and segment performance.
- [ ] Promote only when predeclared sample-size, proper-score, calibration, stability, and operational gates pass.
- [ ] Retain champion/challenger records and automatic rollback on material regression.

## Current verified starting point (2026-12-21)

- The main branch contains independent Poisson and Dixon–Coles probability components, probability metrics, and an availability-aware Over 2.5 walk-forward scoring component.
- These are not evidence that either model has been trained or validated on eligible historical data.
- The current MODEL-12 data-readiness report records zero strictly eligible chronological rows in the pinned WFD snapshot because kickoff precision and result-publication availability timestamps are missing.
- Therefore Section A begins with model-fitting/evaluation completion, but real-data training remains blocked until a qualifying historical source and provenance are available.
- Do not start Sections B–D by fitting on synthetic or date-only data. Their implementation may proceed behind tested interfaces, but promotion and performance claims remain blocked by data eligibility.

## Definition of done

A model is complete only when its implementation, unit/integration tests, deterministic reproducible training procedure, chronological out-of-sample report, calibration diagnostics, baseline comparison, documented limitations, and promotion status are all recorded. “Implemented”, “trained”, “validated”, and “production-approved” are separate states.
