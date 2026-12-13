# Strict result-version binding

Strict historical feature construction and walk-forward evaluation must bind every
visible result-availability ledger entry to an explicit `CanonicalResultVersion`
score snapshot with the same `(match_id, version_id)` key.

The canonical match row's current score is not sufficient evidence for a
historical version: it may contain a later correction. In strict mode, missing
snapshots fail closed even when the ledger contains only one version. This
prevents a current canonical score from silently standing in for a score version
whose identity was never verified.

Non-strict compatibility paths retain their legacy behavior. They are not
suitable for claims of strict historical validity.

## Operator requirements

- Preserve each source-backed availability timestamp and evidence reference.
- Assign stable version IDs to immutable score snapshots.
- Supply one score snapshot for every version that may be selected at a cutoff.
- Never infer publication time from bulk retrieval time.
- Do not manufacture versions or timestamps for date-only historical records.
- Keep strict mode disabled for datasets whose version evidence is incomplete;
  report the excluded coverage rather than filling gaps.
