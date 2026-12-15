# Consolidated Over 2.5 training preflight (TRAINING-27)

TRAINING-27 combines the existing dataset-readiness, dataset-quality,
feature-temporal-integrity, feature-dependency-lineage, and point-in-time
Over 2.5 label-eligibility reports into one fail-closed research preflight.

The readiness, quality, and temporal reports must carry the same non-empty
dataset fingerprint. All four dataset/feature audits must explicitly pass.
The label report must identify the Over 2.5 market and meet the configured
minimum eligible-label ratio (default 98%). Missing or invalid report data
is rejected rather than inferred.

This is an orchestration gate only. It does not rerun component audits,
authenticate report contents, train or evaluate a model, authorize forecasting,
change market activation, modify data, or establish production readiness.
Historical provider corroboration remains a separate diagnostic; it is not
treated as proof that a result is true.
