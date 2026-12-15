# MODEL-11 unordered historical snapshot training

## Decision

MODEL-11 may be fitted experimentally from a checksum-verified historical
snapshot without historical result-publication timestamps. This is a separate
non-chronological fitting path. It does not relax the strict evidence resolver
or the existing chronological benchmark.

## What this training path does

- Fits competition-specific Poisson attack/defence rates from final scores.
- Does not read, sort by, impute, or otherwise use match dates, kickoff times,
  retrieval times, or result-publication timestamps.
- Can therefore include date-only and unknown-date rows for static parameter
  estimation, subject to exact row-level licence approval and ordinary row
  quality checks.
- Requires at least 20 approved rows and four distinct teams per competition.
- Records the source release SHA-256 and a deterministic training dataset
  fingerprint.

## What it cannot establish

Because this fit has no event chronology or prediction-time information set,
it is not a rolling-origin backtest, chronological validation, real-world
benchmark, or evidence of future-match accuracy. Its estimated rates are
experimental in-sample parameters only. The result must not be used as an
authorized forecast, production model, or model-performance claim.

## Rights gate

The caller must provide an explicit allowlist of exact row-level
`upstream_licence` values after reviewing the source terms. Rows with other
licence strings are excluded and counted. An empty allowlist fails closed.
The dataset-level declared licence does not override row-level upstream terms.

## Next required input

A canonical WFD v1.0.0 archive artifact, its independently verified expected
SHA-256, and the row-level licence audit. The current repository does not
contain the historical archive bytes, so this implementation can be tested
with synthetic records but cannot yet produce a real-data fitted model.
