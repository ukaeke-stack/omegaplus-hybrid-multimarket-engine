# Shadow Monitoring Acceptance Protocol

## Purpose

This protocol governs the period after a market is admitted as a shadow candidate. A shadow forecast is recorded for audit and evaluation only. It is not a recommendation, wager instruction, or production-approved prediction.

## Required record linkage

Every monitored observation must join, by immutable identifiers:

- forecast record: fixture, catalogue market ID, model version, generation time, kickoff time, ordered outcomes, raw probabilities and calibrated probabilities;
- exact pre-match quote snapshot: provider, bookmaker, market, period, line, selections, quoted time and retrieval time;
- result version: fixture, settlement source, revision, settlement time and evidence reference;
- settlement: winning selection and settlement type.

Do not join on display names or approximate timestamps. Missing or ambiguous links remain unresolved and are excluded from scored metrics while being counted in coverage reports.

## Monitoring dimensions

Report each market ID and line independently. Never pool different market contracts merely because their labels look similar.

1. **Coverage:** eligible fixtures, generated forecasts, missing forecasts, missing quote snapshots, unresolved identities, unsettled fixtures and voided fixtures.
2. **Integrity:** duplicate forecast identities, immutable-content collisions, post-kickoff generations, quotes unavailable at forecast time, corrected result versions and settlement conflicts.
3. **Probability quality:** multiclass log loss and Brier score for mutually exclusive outcomes; binary log loss and Brier score for binary markets. Preserve raw and calibrated scores separately.
4. **Benchmarking:** paired model-minus-bookmaker score deltas on exactly the same fixtures and outcome universe. Report the paired sample count and quote coverage.
5. **Calibration:** reliability bins with counts and uncertainty intervals. Do not publish a bin with an inadequate denominator as evidence of calibration.
6. **Stability:** metrics by competition, season, time period and rolling origin where sample size permits. Flag deterioration rather than hiding it in a pooled average.

## Minimum reporting rules

- Always show denominator, numerator, missingness and evaluation window beside each metric.
- Separate forecast count from settled forecast count.
- Keep voids, postponed fixtures and unresolved settlements visible; do not silently count them as losses or wins.
- Use only result versions that were available under the declared evaluation protocol. Preserve corrections as new versions and make revised reports reproducible.
- Do not infer expected value or profitability from accuracy, log loss, Brier score or a favourable historical return on a small sample.
- Do not tune thresholds on the final untouched test period.

## Alert conditions

A monitoring run must flag, at minimum:

- any forecast generated at or after kickoff;
- any quote retrieved or quoted after the forecast decision time;
- any unknown catalogue market, outcome-order mismatch or malformed probability vector;
- any duplicate identity with changed immutable content;
- any conflicting provider result or unresolved canonical fixture identity;
- a material fall in fixture, quote or settlement coverage;
- deterioration in proper scoring metrics against the frozen baseline or paired bookmaker benchmark;
- a model-version change without a new, traceable evaluation record.

Alerts are review triggers, not automatic model changes.

## Promotion policy

Shadow monitoring cannot approve production. A separate human release review must verify source licensing and provenance, point-in-time availability, catalogue and settlement correctness, independent chronological evaluation, adequate sample sizes, calibration, paired benchmark results, operational monitoring and rollback procedures. A market remains research-only or blocked when any required evidence is missing.

No universal numeric threshold is defined here. Thresholds must be pre-registered per market and competition based on prevalence, sample size, risk tolerance and the frozen evaluation design; arbitrary shared thresholds create false confidence.

## Reproducibility

Each report should record the report-generation timestamp, code revision, dataset/result snapshot identifiers, market catalogue version, model version, evaluation window, inclusion/exclusion counts and threshold configuration. Re-running against the same immutable inputs and code revision should produce the same scored rows and aggregate metrics.
