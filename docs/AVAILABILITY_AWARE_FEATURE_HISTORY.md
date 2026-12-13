# Availability-aware feature history

## Purpose

The v2 feature builder now accepts the result-availability ledger. For each
forecast fixture, a prior match contributes to rolling form only when:

1. its kickoff is strictly earlier than the forecast kickoff; and
2. its evidenced `result_available_at_utc` is less than or equal to that
   forecast kickoff.

The retrieval timestamp is audit metadata only. It is never treated as a
publication or availability timestamp. A missing ledger entry is excluded from
history in ledger-enabled mode. Strict mode can be selected with
`require_result_availability=True`, which rejects calls that omit the ledger.

## Current version-binding limitation

`CanonicalMatchV2` identifies a match but does not yet identify the result
version represented by its score. The feature builder therefore fails closed
when the supplied ledger contains more than one version for a match. It does
not guess which score belongs to an earlier version. Supporting corrected
results requires adding a version identifier to the canonical result record
and binding each score snapshot to that identifier before training.

## Scope

This is an integration seam, not proof that the historical dataset is
point-in-time complete. The repository still needs source-backed availability
evidence for each historical result, provider adapters that preserve result
versions, and walk-forward orchestration that calls the builder in strict
mode. Until those exist, a backtest must not be described as fully
availability-safe merely because this API is available.
