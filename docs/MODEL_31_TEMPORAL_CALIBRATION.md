# MODEL-31 — Manifest-bound temporal calibration integration

## Purpose

Connect the rolling-origin Over 2.5 evaluator to the standalone reliability
diagnostics without treating calibration output as independent proof of data
quality or model skill.

## Enforced checks

- Accept only the Over 2.5 research evaluator contract.
- Require unique canonical fixture records and unique fold identifiers.
- Bind every forecast to a known fold and verify its kickoff falls inside that
  fold's half-open evaluation window.
- Reconcile every forecast's binary Over 2.5 outcome against the canonical
  settled score.
- Require exact equality between forecast fixture IDs and the evaluator's
  declared evaluation fixture IDs.
- Require all evaluator training fixture IDs to resolve to canonical records.
- Calculate an overall calibration report and per-fold reports only when each
  fold meets the configured minimum sample size.
- Fingerprint the combined temporal/calibration evidence deterministically.

## Limitations

This integration does not authenticate providers, verify data licenses, prove
dataset completeness, or verify protected holdout custody. Canonical records
are trusted inputs supplied by the caller. Per-fold calibration is omitted
when the fold is underpowered rather than being inferred from pooled results.
Rolling-origin training and evaluation IDs can overlap across different folds;
this is recorded as a diagnostic and is not automatically treated as leakage.

## Safety boundary

The output is research-only. It cannot select a champion, authorize forecasts,
enable production, or authorize wagering. Any promotion review must continue
through the separate registry-bound evidence and approval workflow.
