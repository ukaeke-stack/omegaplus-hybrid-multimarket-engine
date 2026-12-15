# TRAINING-13 — Feature-selection sensitivity analysis

## Purpose
Determine whether market-specific feature relevance conclusions depend materially on analyst-selected sample thresholds, missing-data tolerance, or top-k ranking cutoffs. This is a training-only robustness diagnostic.

## API
Use `audit_market_feature_sensitivity(training_rows, market_ids=[...], scenarios=[...])`. Each scenario has a unique `scenario_id`, integer `minimum_class_samples` (at least 2), integer `minimum_feature_samples` (at least 4), `maximum_missing_rate` (0–1), and integer `top_k` (at least 1). At least two scenarios are required.

## Missingness handling
For each requested market, missingness is measured only among rows with a non-null target. A missing feature key and an explicit null both count as missing. The configured maximum missing rate is an eligibility filter applied after the underlying association calculation; it does not impute values. Associations continue to use the pairwise-observed values and the underlying minimum sample/class-support requirements. The report exposes missingness rates and insufficient-evidence records.

## Outputs
The report includes each scenario's selected feature set and ranking, per-feature missingness, and pairwise scenario comparisons with shared/exclusive selections and Jaccard overlap. Scenario differences are sensitivity evidence, not a statistical significance test and not predictive performance.

## Boundaries
Only training rows are accepted. Do not include validation/test rows when tuning these diagnostic settings. No feature is automatically selected, removed, or transformed. No model fitting, evaluation, forecasting, or production authorization is performed. Inputs are not mutated and the report is deterministically fingerprinted.
