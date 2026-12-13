# Autonomous Strategy Research Lab

## Purpose

The Strategy Lab searches for, tests, and ranks candidate forecasting strategies using reproducible historical experiments and prospective shadow forecasts. It is a research system, not an unrestricted self-modifying production model.

The Lab may propose new feature sets, model families, ensemble weights, market-specific thresholds, calibration methods, and routing policies. It must never promote a strategy merely because it wins on one backtest or a small sample.

## Learning cycle

1. **Observe:** ingest versioned, provenance-backed match, feature, odds, prediction, and settlement records. Preserve the information-availability timestamp for every input.
2. **Generate candidates:** create candidates from a versioned strategy grammar. Examples include alternative time-decay windows, home/away strength formulations, Dixon-Coles versus independent Poisson variants, feature subsets, calibration methods, and ensemble weights. Every candidate records its parent, parameters, code version, market contract, and hypothesis.
3. **Pre-register:** freeze the candidate definition, target market, data fingerprint, temporal folds, benchmark set, metrics, and promotion rule before evaluation.
4. **Evaluate chronologically:** use rolling-origin folds with strict prediction-time feature cutoffs. Keep the final holdout sealed. Compare against simple prevalence/league baselines, the current champion, and a valid market-implied benchmark when timestamped odds exist.
5. **Stress-test:** measure performance by competition, season, home/away cohort, odds band, and data-coverage cohort. Report sample sizes and uncertainty; flag sparse or unstable segments.
6. **Shadow:** run eligible candidates alongside the champion on genuinely future fixtures. Predictions are immutable and timestamped before kickoff.
7. **Promote or reject:** promotion requires all pre-registered gates to pass. Rejected candidates remain in the experiment ledger with reasons and reproducible artefacts.
8. **Monitor and roll back:** monitor calibration, log loss/Brier score, coverage, drift, and (only with reliable odds and settlement) net returns. A failed live gate disables the candidate and restores the last approved champion.

## Required experiment record

Each experiment must persist:

- Unique experiment ID and creation timestamp.
- Market catalogue ID and exact settlement contract.
- Candidate strategy ID, parent/champion ID, parameters, hypothesis, and code version.
- Training data fingerprint, source provenance, feature version, and maximum information cutoff.
- Pre-registered temporal folds and untouched holdout identifier.
- Baselines and champion version.
- Per-fold and aggregate metrics, sample sizes, confidence intervals, calibration diagnostics, and segment results.
- Shadow forecast count, timestamp integrity, settlement completeness, and monitoring status.
- Decision state (proposed, evaluated, shadow, approved, rejected, retired) plus decision reason and approver/policy version.

Experiment records and forecast outcomes are append-only. Corrections create new versions; they do not rewrite prior evidence.

## Promotion gates

A candidate is ineligible if any of the following is true:

- Training or feature data contains information unavailable at the forecast cutoff.
- The candidate was not evaluated on the same market contract and comparable folds as its benchmark.
- The untouched holdout was used during candidate generation, tuning, or repeated model selection.
- Required sample size, source coverage, settlement completeness, or uncertainty criteria are not met.
- Improvement is limited to one narrow segment while materially degrading other sufficiently sampled segments.
- Calibration deteriorates beyond the market-specific tolerance.
- Performance improvement does not survive multiple-comparison control or a pre-registered minimum-effect threshold.
- Prospective shadow evidence is absent when the market's release policy requires it.

Exact minimum sample sizes, confidence levels, non-inferiority margins, and market-specific thresholds must be configured and versioned before experiments run. They must not be chosen after seeing results.

## Autonomy boundaries

Allowed without human approval:
- Generate candidate configurations inside an approved strategy grammar.
- Run reproducible offline experiments within compute and data budgets.
- Rank candidates, write experiment reports, and reject weak candidates.
- Start shadow evaluation after data-integrity and leakage checks pass.

Requires explicit release approval:
- Change a market's research/live status.
- Replace the champion used for user-facing predictions.
- Change settlement definitions, data-source permissions, risk limits, or promotion policy.
- Publish performance claims or enable automated wagering.

The Lab does not place bets, alter bookmaker accounts, fabricate missing data, or claim profitability from backtests.

## Build sequence

1. Implement typed strategy, experiment, fold-result, and promotion-decision contracts.
2. Add an append-only experiment registry with deterministic IDs and idempotent writes.
3. Implement candidate generation from a bounded, versioned strategy grammar.
4. Connect the registry to the leakage-safe rolling-origin evaluator and market-specific baselines.
5. Add statistical comparison, calibration and segment stress tests.
6. Add shadow forecasting and settlement reconciliation.
7. Add champion registry, approval workflow, monitoring, and rollback.
8. Expose experiment history and evidence through the API and Performance Centre.

## Definition of done

The Strategy Lab is not considered operational until it can reproduce a candidate experiment from its stored manifest, demonstrate leakage-safe out-of-sample comparison, preserve immutable results, reject underpowered or unstable candidates, and run a prospective shadow cycle. A self-described learning loop without these controls is not acceptable.