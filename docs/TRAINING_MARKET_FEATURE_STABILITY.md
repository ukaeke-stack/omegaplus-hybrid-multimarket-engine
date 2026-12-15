# TRAINING-12 — Market feature-ranking stability across chronological windows

## Purpose
Measure whether descriptive market-specific feature relevance rankings persist across explicitly ordered training periods. This is a stability diagnostic, not a model-performance test or proof of predictive value.

## Input contract
Call `audit_market_feature_stability(windows, market_ids=[...])`. Each window contains a unique `window_id`, timezone-aware ISO-8601 `start_time` and `end_time`, and non-empty `rows` using the TRAINING-11 schema: `row_id`, numeric/null `features`, and binary/null `targets`. Intervals are half-open and must be chronological and non-overlapping. Row IDs must be unique across all windows. Each requested market must exist in the market catalogue and have target values in every window.

## Evidence
The report preserves per-window relevance evidence and reports feature support coverage, observed ranks, mean/range of rank, association-sign consistency, and pairwise top-k Jaccard overlap. Unsupported feature/window combinations are omitted from rank comparisons and are identified through coverage; they are never treated as zero association. The per-window association routine retains its minimum feature/class support checks.

## Data boundary and limitations
Only explicitly supplied training windows are accepted. Validation and test partitions must not be passed to this audit; reserve them for separate model selection/evaluation governance. This implementation does not fit models, select/drop features, tune hyperparameters, evaluate forecasts, or authorize production. Rankings are truncated to the configured top-k by the underlying relevance audit, so features outside that cutoff are not ranked in this comparison. Pairwise overlap is descriptive; no claim of statistical significance or predictive performance is made.

## Determinism
Inputs are not mutated. The complete report receives a deterministic SHA-256 fingerprint.
