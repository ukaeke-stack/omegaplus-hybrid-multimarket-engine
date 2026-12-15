# Strict feature-label alignment boundary

`validate_feature_label_alignment` is a fail-closed audit boundary between partitioned point-in-time features and separately governed historical outcome labels.

## Checks

- Verifies the canonical records and eligibility manifest cover the same unique match IDs.
- Recomputes the chronological partition fingerprint, validates the split time boundaries, and confirms partition membership against canonical kickoff timestamps.
- Requires feature and label artifacts to reference the same eligibility and partition fingerprints.
- Verifies the separate label artifact fingerprint over its complete label and exclusion content.
- Confirms every feature target matches its canonical kickoff, competition, and stable team identities, and that each split's ordered target IDs exactly match the partition manifest.
- Confirms labels and explicit exclusions account for every target in the same split without duplicates or cross-split leakage.
- Requires an explicit final-result status on every emitted label; a populated score and an availability timestamp alone are not treated as proof that the result is final.
- Validates the Over 2.5 market identity, outcome domain, label availability interval, and source/evidence/licence provenance.

## Output boundary

The result contains counts, fingerprints, and target identifiers only. It does not combine feature values with outcome values, serialize training examples, fit a model, evaluate forecasts, or authorize production. Incomplete label coverage is reported as incomplete rather than treated as a successful complete dataset.

The feature assembly fingerprint is treated as an upstream lineage identifier; this validator checks its syntax and cross-artifact references. The partition and label fingerprints are recomputed from their available manifest/artifact contents.
