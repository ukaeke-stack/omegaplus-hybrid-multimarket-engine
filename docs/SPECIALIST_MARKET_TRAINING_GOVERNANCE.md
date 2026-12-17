# Specialist market training and release governance

## Purpose

OMEGAPLUS uses shared football data and feature infrastructure with market-specific prediction contracts, training targets, validation reports, and release gates. A market must never borrow another market's confidence score or validation result.

This document is the implementation contract for the specialist-model programme. It does not activate any planned market and does not claim that a model has been trained or validated on real football data.

## Architecture

1. **Shared, time-safe data layer**: canonical fixtures, teams, competitions, season identifiers, kickoff timestamps, source provenance, and feature availability timestamps.
2. **Shared football representation**: team attack/defence strength, competition scoring environment, home advantage, form and other features that pass the pre-kickoff availability check.
3. **Market-specific target builders**: derive labels from verified settlement facts using the exact market settlement contract.
4. **Specialist estimators or adapters**: each market has an explicit market ID, target definition, model version, fit cutoff, and probability output contract.
5. **Market-specific evaluation**: chronological holdout, baseline comparison, calibration, uncertainty, subgroup diagnostics, and prospective shadow tracking.
6. **Exact-market router**: routes only to a registered specialist for the requested market. No fallback to a different market is permitted.

Shared features and latent goal distributions may be reused. Training labels, calibration, evaluation, release decisions, and reported confidence remain market-specific.

## Market target and probability contracts

| Market ID | Target contract | Output contract |
| --- | --- | --- |
| over_2_5 | 1 when regulation-time total goals >= 3; otherwise 0 | Binary over/under probabilities |
| match_result_1x2 | Regulation-time home win, draw, or away win | Three-class probabilities |
| double_chance | Union of the relevant 1X2 outcomes | Three overlapping event probabilities; they do not sum to one |
| both_teams_to_score | Yes iff each team scores >= 1 regulation-time goal | Binary yes/no probabilities |
| under_2_5 | 1 when regulation-time total goals <= 2; otherwise 0 | Complement of the same 2.5-goal event; separately reported and checked |
| correct_score | Exact regulation-time home/away scoreline | Scoreline distribution with explicit tail handling |
| total_corners_9_5 | Provider-settled total corners against the exact line | Binary probabilities; provider rules and source required |
| total_cards_4_5 | Provider-settled total cards against the exact line | Binary probabilities; provider rules and source required |
| asian_handicap | Win/push/loss under a specified handicap line | Line-specific categorical probabilities |
| home_team_over_0_5, away_team_over_0_5 | Team-specific regulation-time goal threshold | Binary probabilities |
| half_time_result | Home/draw/away at half-time | Three-class probabilities |
| half_time_full_time | Ordered half-time and full-time regulation outcomes | Nine-class probabilities |

The catalogue's current market IDs and settlement descriptions are authoritative. If a market definition changes, version the contract and its target builder; do not silently reinterpret historical labels.

## Important model-sharing rules

- A coherent joint score distribution can produce 1X2, total-goals, team-goals, BTTS, and correct-score probabilities. This is permitted only when each market's probability semantics are exact and each output passes its own evaluation and calibration gate.
- Double chance is mathematically derived from 1X2 probabilities: P(1X) = P(home) + P(draw), P(X2) = P(draw) + P(away), and P(12) = P(home) + P(away). These three events overlap and must not be normalized to sum to one. A separately fitted model is not required merely to duplicate this arithmetic, but double-chance reliability must be evaluated independently on its own settled selections.
- Over 2.5 and Under 2.5 are complements under the same regulation-time settlement rule. They should remain internally consistent; do not train contradictory independent probabilities. Report and validate both sides.
- Corners, cards, and handicap markets require their own source-specific labels and settlement definitions. Goal-only data cannot train them.
- A market's confidence must be its calibrated event probability, not a generic model score or the percentage of historical selections that happened to win.

## Dataset and leakage requirements

Every training/evaluation row must identify the fixture, market, label schema, kickoff, competition, season, source references, and relevant feature availability timestamps. The dataset manifest must record row counts, date coverage, schema/label version, source provenance, duplicate resolution, and a content fingerprint.

Reject or quarantine:
- duplicate or conflicting fixture identities that have not been resolved;
- missing, abandoned, postponed, or non-final settlement records;
- labels whose source or settlement basis cannot be verified;
- any predictor published at or after kickoff;
- post-match statistics, final lineups, or final scores used as pre-match features;
- any train/validation/test overlap that violates the chronological split.

Use chronological train, validation, and untouched test periods. Fit preprocessing, feature selection, hyperparameters, and calibration only using the permitted earlier partitions. Preserve the untouched test set for final evaluation.

## Required per-market evidence before release

For each market independently, publish:
- dataset manifest and target-builder version;
- training cutoff and chronological split manifest;
- model artifact identity, code version, feature version, and fit timestamp;
- sample count, class prevalence, and competition/season coverage;
- appropriate proper scoring rules (binary or multiclass log loss and Brier);
- calibration diagnostics and uncertainty intervals where sample size permits;
- comparison with simple historical and market-implied baselines where valid;
- subgroup and temporal stability diagnostics;
- prospective shadow results and a documented release decision.

Accuracy alone is insufficient. A market must not be promoted because it has a high hit rate on a small or selectively chosen sample. Any threshold used to publish selections must be chosen on validation data and frozen before test.

## Lifecycle states

- **planned**: contract/catalogue entry exists; prediction routing is blocked.
- **research**: implementation may be exercised in controlled research; not approved for public or production recommendations.
- **shadow**: predictions are recorded prospectively but not presented as approved picks.
- **approved**: all market-specific gates are satisfied and an explicit release decision is recorded.
- **suspended**: drift, data-quality failure, or operational issue blocks use.

Transitions require evidence and must be auditable. Passing synthetic unit tests proves software behavior only; it does not prove predictive skill. A catalogue entry or router registration is not evidence of training, calibration, or production readiness.

## Current status

The codebase currently has an explicit market catalogue and exact-market routing. The catalogue marks Over 2.5 as research-only and the other listed markets as planned. The initial independent-Poisson goal model and train-only expected-goals estimator are engineering baselines; they are not evidence of real-world predictive performance. Independently verified historical data, source audit, model fitting, untouched chronological testing, calibration, and prospective shadow evidence remain required.

No market is approved for production by this document.