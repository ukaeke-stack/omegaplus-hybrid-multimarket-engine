# Feature dependency lineage audit (TRAINING-26)

TRAINING-26 adds a read-only audit for explicit cross-match feature dependencies.
Each dependency ID must resolve through a caller-supplied match registry with a
timezone-aware kickoff and split assignment. Dependencies after the target
prediction cutoff are flagged. A training row may not depend on validation or
test matches; a validation row may not depend on test matches. Historical
dependencies are permitted only when their kickoff is no later than the
prediction cutoff.

Unknown dependency IDs fail closed and are never presumed safe. Duplicate
dependency IDs and malformed registry metadata are rejected. The report is
diagnostic only: it does not alter data or authorize training, evaluation,
forecasting, or production.

The audit trusts the supplied registry and declared dependency lists. It
cannot discover hidden lineage or independently prove registry correctness.
The existing TRAINING-08 audit remains responsible for feature availability,
ingestion timing, source-event timing, target-outcome flags, and chronological
split-window checks; this stage complements rather than replaces it.
