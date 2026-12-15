# Training feature selection and multicollinearity audit (TRAINING-10)

This read-only diagnostic accepts training rows only. It does not accept a
train/validation/test bundle, so held-out rows cannot influence these statistics.

## Diagnostics
- Per-feature observed count, missingness, distinct values, population variance,
  and dominant-value share.
- Constant, near-constant, all-missing, and high-missingness review flags.
- Pairwise Pearson or Spearman correlation using pairwise complete observations.
- Configurable absolute-correlation threshold and minimum pair sample count.
- Deterministic SHA-256 report fingerprint; input rows are not mutated.

## Leakage and selection boundary
The report recommends manual review only. It does not drop features, fit
transformations, train models, evaluate models, forecast, or authorize production.
No target association is calculated because market-specific label semantics and
label timing need a separate leakage-safe contract. Feature-selection decisions
must use training data only. Validation can later provide controlled confirmation;
the held-out test set remains untouched until final evaluation.

Pairwise complete-case correlations may use different samples for different
pairs. Pearson measures linear association; Spearman measures monotonic rank
association. High correlation does not prove either feature is expendable.
Constant columns have undefined correlations and are reported separately.
This audit does not establish source licensing, feature provenance, temporal
availability, or semantic consistency; use the other dataset and temporal audits.
