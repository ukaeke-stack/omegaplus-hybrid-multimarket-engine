# Leakage-safe training dataset materialization

This increment adds a research-only materialization boundary after the existing historical eligibility, chronological partition, point-in-time feature, final-label, alignment, and schema-specification checks.

## Materialized example

Each example contains target identity, kickoff, competition and stable team identities; point-in-time feature values and their feature-source provenance; a binary Over 2.5 label (under = 0, over = 1); and separate final-result label provenance.

Feature and label provenance remain separate. Null feature values are preserved. No imputation, scaling, normalization, model fitting, evaluation, forecasting or deployment occurs.

## Leakage controls

- The existing alignment validator must pass with complete coverage before materialization.
- The schema specification is validated before any feature/label pair is created.
- Each split is materialized independently; target IDs must match the aligned feature and label sets exactly.
- Each target is emitted once, under its existing chronological split.
- Only labels marked final and already validated for result availability and licensing evidence are encoded.
- The upstream point-in-time feature builder remains responsible for strict pre-kickoff source availability and exclusion of target self-reference.

The resulting dataset fingerprint includes the validated schema fingerprint, lineage fingerprints, split membership, feature values, label values and retained provenance. This is a research artifact only and does not authorize model training or production use.
