# Canonical v2 training eligibility audit

The v2 canonical schema can store both date-only results and timestamped
results. Storage eligibility is not the same as eligibility for a
kickoff-ordered training pipeline.

`audit_v2_training_eligibility()` applies two explicit gates to every row:

1. A verified timezone-aware kickoff timestamp is required. Date-only rows
   remain preserved in canonical storage but are excluded from kickoff-ordered
   feature generation.
2. The row-level upstream licence must match a caller-supplied, non-empty
   training licence allowlist. The code does not infer legal permission from
   the dataset-level release licence or silently treat a licence as approved.

The audit rejects duplicate match IDs, reports counts by upstream licence and
competition, records all exclusion reasons, and sorts eligible records
chronologically. It does not resolve team aliases, verify the factual accuracy
of scores, assess the legal sufficiency of attribution, or create a training
dataset.

## Important boundary

The allowlist must be populated only after an explicit rights review. A caller
passing an allowlist is making a configuration decision; the audit is not a
legal opinion. Do not add a source or licence to the allowlist merely because
the row can be parsed.

No historical release is downloaded, imported, or promoted by this module.
