# Partitioned point-in-time feature assembly

`build_partitioned_point_in_time_features` composes the chronological membership manifest with the per-target point-in-time feature assembler. It creates separate feature rows for each train, validation and test target; it does not create labels or training examples.

## Validation of the partition boundary

Before feature construction, the composition function checks that:
- the eligibility manifest covers exactly the canonical input records;
- the partition manifest references that eligibility fingerprint;
- the partition schema, SHA-256 fingerprint, counts, exclusions, boundaries and membership are internally consistent;
- each target's stored kickoff matches its canonical timestamp;
- targets occur in exactly one split, are eligible and have resolved stable team IDs;
- each target is assigned to the split implied by the half-open chronological windows.

A tampered membership list or changed exclusion list fails fingerprint validation.

## Temporal replay policy

Each target is assembled independently using its own kickoff cutoff. Eligible historical matches can contribute only if both their kickoff and independently evidenced availability timestamp are strictly earlier than the target kickoff. Availability exactly at kickoff is excluded.

This implements chronological replay rather than freezing all validation/test features at a single split boundary: an earlier validation or test match may become history for a later target only after its availability evidence says the result was available. The later target's own result is always excluded from its own feature row. Retrieval time is never substituted for availability.

## Output and limits

Each split includes its target count, a separate assembly fingerprint and its feature rows. The combined fingerprint binds the eligibility fingerprint, partition fingerprint, window settings and all split outputs. Empty splits are represented explicitly with zero rows and a deterministic fingerprint.

This is a data-preparation boundary only. It does not build labels or training examples, train models, generate forecasts, independently verify source contracts or provider rights, or authorize production. Training authorization and production readiness remain false.
