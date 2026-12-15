# MODEL-11 unordered historical snapshot training

## Decision

MODEL-11 has now been fitted experimentally from the pinned WFD v1.0.0
historical snapshot without historical result-publication timestamps. This is a
separate non-chronological fitting path. It does not relax the strict evidence
resolver or the existing chronological benchmark.

## Completed training run

- Raw WFD archive SHA-256: `cdaa881c3e5816bc729d7e0f2050644899f4092f007099f55aa418ec11eaddb8`.
- Canonical snapshot SHA-256: `d513eca971ddf7bd48ebd9a4f3a48de5a5dd3e833bd4123cc30da4ed2ece2c3a`.
- Canonical accepted rows: **114,465**.
- Row-level licence audit: **114,465 rows marked `CC0-1.0`**; the training allowlist was explicitly set to `CC0-1.0`.
- Training rows: **114,399**.
- Competitions fitted: **42**.
- Competitions skipped: **6**, containing 66 rows in total because they did not meet the minimum of 20 rows and four teams.
- All 42 optimizers reported successful convergence.
- Optimizer: SciPy L-BFGS-B with analytic gradients, per-match Poisson negative log likelihood and L2 regularization (`0.05`).
- Fit artifact SHA-256: `92018bfc68ef5843f1124811d0e4e77661f0ccc3014411ad1c6db199b10b4f02` (canonical payload digest excluding its own field).\n- Downloadable JSON file SHA-256: `23c884f928cc23f89ec451c4a4c27ba8483b29aa38445b46bb34674bdb449ec5`.

The source release declares CC BY 4.0 and its attribution requirement is
retained: Matt Crawford, World Football Database; DOI
`10.5281/zenodo.24420784`. The row-level `CC0-1.0` values were used as the
explicit training allowlist; this does not replace the dataset-level
attribution requirement.

## What this training path does

- Fits competition-specific Poisson attack/defence rates from final scores.
- Does not read, sort by, impute, or otherwise use match dates, kickoff times,
  retrieval times, or result-publication timestamps.
- Can include date-only and unknown-date rows for static parameter estimation,
  subject to exact row-level licence approval and ordinary row-quality checks.
- Requires at least 20 approved rows and four distinct teams per competition.
- Records the raw release checksum, canonical snapshot checksum and a
  deterministic per-competition training dataset fingerprint.

## What it cannot establish

Because this fit has no event chronology or prediction-time information set,
it is not a rolling-origin backtest, chronological validation, real-world
benchmark, or evidence of future-match accuracy. Its estimated rates are
experimental in-sample parameters only. The result must not be used as an
authorized forecast, production model, or model-performance claim.

The strict MODEL-11 eligible WFD benchmark count remains **zero**. No
benchmark, forecasting, or production authorization is granted by this
training run.

## Reproduction

Install the optional training dependencies and run the checked-in CLI against
the same raw archive and canonical snapshot:

```bash
pip install -e ".[training]"
python scripts/train_model_11_wfd_snapshot.py \
  --source-archive data/wfd-match-results-v1.0.0.zip \
  --source-release-sha256 cdaa881c3e5816bc729d7e0f2050644899f4092f007099f55aa418ec11eaddb8 \
  --input data/canonical-v2.csv \
  --expected-canonical-sha256 d513eca971ddf7bd48ebd9a4f3a48de5a5dd3e833bd4123cc30da4ed2ece2c3a \
  --approved-training-license CC0-1.0 \
  --output artifacts/model-11-wfd-unordered-fit.json
```

The fit artifact contains competition-specific parameters, training counts,
optimizer diagnostics, checksums and explicit authorization flags.
