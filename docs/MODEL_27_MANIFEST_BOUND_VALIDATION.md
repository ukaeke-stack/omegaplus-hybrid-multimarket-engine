# MODEL-27 — Manifest-bound retraining evaluation

## Purpose

MODEL-27 connects MODEL-26 dataset provenance manifests to the MODEL-24
retraining evidence gate. It requires three content-addressed manifests:
baseline training, candidate training, and holdout.

## Enforced bindings

- Each manifest is verified against its canonical content fingerprint.
- Baseline and candidate manifests must have the `train` role; the evaluation
  manifest must have the `holdout` role.
- MODEL-24 training-data and holdout fingerprints must exactly match the
  corresponding manifest fingerprints.
- Both training manifests' windows and settlement cutoffs must not extend past
  the declared training cutoff.
- Holdout manifest window boundaries must exactly match the evaluation window.
- Evaluation time must not precede the holdout manifest's settlement cutoff.
- Fixture identifiers in either training manifest must be disjoint from the
  holdout fixture identifiers.
- The final report fingerprint covers the MODEL-24 report and all three
  manifest fingerprints, preserving the report schema expected by MODEL-25.

## Safety boundary

This adapter verifies manifest content, temporal consistency, and fixture-ID
separation only. It does not authenticate providers, verify licenses, prove
that source references are genuine, independently establish label truth or
completeness, or recalculate statistical metrics and p-values. A passing report
is still caller-attested evidence and is not, by itself, champion approval,
forecasting authorization, or deployment approval.
