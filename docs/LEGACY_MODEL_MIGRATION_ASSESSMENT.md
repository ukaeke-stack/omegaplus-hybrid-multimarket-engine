# Legacy OMEGAPLUS model migration assessment

## Scope inspected

The legacy `ukaeke-stack/Omegaplus-Pro-AI` repository contains application-side JavaScript modules including:

- `independent-stats.js`: fetches recent form and xG-related inputs from Sofascore and Understat, then derives goal and result probabilities.
- `model-ensemble.js`: derives Poisson-style goal probabilities and combines selected signals.
- `correct-score.js`: derives a scoreline distribution using market-implied goal estimates, form, xG, and an ESPN lookup.
- `sportmonks-results.js`, `goal-api-results.js`, and `result-sources.js`: retrieve and reconcile fixture/result feeds.

## Migration decision

These modules are **not yet production-ready training assets** for this research engine. They are application-oriented JavaScript code, not versioned trained model artifacts. The inspected implementation includes live-provider fetching, in-memory caches, fallback values, and some broad team-name matching. Those behaviors must not be copied wholesale into the historical research pipeline.

The reusable concepts are:
- Poisson goal-count probability calculations.
- Explicit Over 1.5 / Over 2.5 and BTTS outcome definitions.
- Multi-source result reconciliation with conflict blocking.
- Independent form and expected-goals feature families.

## Required work before porting

1. Extract pure mathematical functions into isolated, dependency-free modules.
2. Add unit tests against independently calculated probability cases.
3. Separate pre-kickoff features from post-match/result data to prevent target leakage.
4. Record provider, retrieval time, source event ID, and feature availability time.
5. Replace substring team matching with reviewed canonical team identifiers.
6. Validate market-implied probabilities after removing bookmaker margin.
7. Compare baselines using chronological train/validation/test windows.
8. Evaluate calibration, log loss, Brier score, and market-specific coverage.
9. Run prospective shadow predictions before any model is promoted.

## Current status

No legacy JavaScript file, historical match dataset, or trained model artifact has been copied into this repository by this assessment. The assessment records what was inspected and defines a safe migration boundary. No predictive performance claim is made.
