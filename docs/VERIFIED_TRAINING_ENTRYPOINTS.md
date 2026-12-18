# Verified training entry points

The `models.verified_training` module is the supported training boundary for
the existing expected-goals and time-decayed Poisson/Dixon-Coles estimators.
It loads a persisted verified artifact, checks its digest and provenance using
the artifact loader, bridges canonical v2 records to legacy feature records,
and returns the fitted model together with immutable training provenance.

## Supported families

- `expected_goals`: existing venue-split shrinkage estimator.
- `poisson_decay`: existing time-decayed venue-split goal-rate model.
- `dixon_coles_decay`: the same time-decayed estimator with the existing
  low-score correction parameter.

## Enforcement boundary

Callers of these functions supply an artifact path, not arbitrary CSV rows or
a raw iterable of legacy MatchRecord objects. A corrupt, incomplete or
unverifiable artifact fails before fitting. The returned provenance includes
the dataset digest, schema, row count, source IDs, approval-reference IDs,
reconciliation reference/source set, fit cutoff and model family.

The approval-reference identifiers are historical provenance pointers captured
when the snapshot was persisted. This training module does not query a live
licence registry or independently validate legal permissions. Snapshot
creation remains gated by the verified dataset builder and its source registry.

## Not yet supported

No logistic-regression trainer was found in the repository paths inspected for
this phase; therefore this PR does not claim logistic training integration.
The current model serialization formats are not changed, and this phase does
not yet produce a self-contained signed model artifact. It does not evaluate,
promote, or deploy trained models. Research training is not production approval.
