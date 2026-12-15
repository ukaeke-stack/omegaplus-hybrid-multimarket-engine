# MODEL-11 unordered historical snapshot training

## Decision

MODEL-11 has now been fitted experimentally from the pinned WFD v1.0.0
historical snapshot without historical result-publication timestamps. This is a
separate non-chronological fitting path. It does not alter the strict evidence resolver or chronological benchmark implementation. Under the MODEL-11 development policy, however, strict WFD benchmark eligibility is no longer a prerequisite for continuing unordered research.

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
benchmark, or evidence of future-match accuracy. The unordered research path
is permitted to continue without those claims. Its estimated rates are
experimental in-sample parameters only. The result must not be used as an
authorized forecast, production model, or model-performance claim.

The strict MODEL-11 eligible WFD benchmark count remains **zero**. This no longer blocks MODEL-11 research. This training run does not grant chronological benchmark, forecasting, or production authorization.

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


## Parameter stability diagnostic (non-chronological)

A separate sensitivity analysis was run against the same checksum-pinned canonical
snapshot and the completed 42-competition fit. It changes regularization and
randomly removes 20% of rows; it does not use match dates or evaluate forecasts.

- Regularization values tested: 0.01, 0.05 (baseline), 0.2 and 1.0.
- Random 80% subsamples: three fixed seeds (11, 29, 47) for each competition.
- Total additional fits: 168 regularization fits plus 126 subsample fits.
- At regularization 0.01, median across-competition attack/defence rank correlation
  against baseline was 0.977 / 0.982.
- At regularization 0.2, median rank correlation was 0.984 / 0.986.
- At regularization 1.0, median rank correlation fell to 0.963 / 0.972. Some
  small competitions were materially less stable; the lowest attack rank
  correlation was 0.582 (World Cup 1950, 22 matches).
- Under random 80% subsampling, median rank correlations were 0.921 / 0.926.
  The 10th-percentile correlations were 0.818 / 0.777, and some small
  tournaments had much weaker stability.

Interpretation: broad team-effect ordering is reasonably stable for many
competitions under moderate regularization changes, but estimates for small
tournaments are sensitive to the sample. This is a parameter robustness
diagnostic only. It does not establish predictive skill, temporal
generalization, or benchmark validity. Team parameters should not yet be
treated as reliable forecasts or compared across competitions.

The reproducible diagnostic is
`scripts/analyze_model_11_parameter_sensitivity.py`. Run it with the
checksum-pinned `canonical-v2.csv` and baseline fit artifact; it writes a
machine-readable JSON report. The analysis report generated for this run has
SHA-256
`4a26569b32b1ff9ae15482e34cf0b9ea7cf63a6ca85ec710e2e32b9e53f23a77`.


## Experimental inference layer

The model now exposes `infer_fixture_markets` for teams present in the same
competition fit. It converts fitted expected-goals rates into 1X2, BTTS and
Over 2.5 probabilities plus the five highest-probability scorelines using an
independent-Poisson score model. The Poisson tails are truncated only after a
numerical residual bound of at most `1e-12` per team.

This is a controlled research interface, not an authorized forecast:
- Both teams must exist in the fitted competition; unseen teams are rejected
  rather than silently assigned average strength.
- The independence assumption and probability calibration have not been
  validated against chronological holdout data.
- The result explicitly carries false benchmark, forecasting and production
  authorization flags.
- These probabilities must not be described as proven match-prediction
  probabilities or used to claim performance.
