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

`CanonicalMatchV2` remains the stable fixture identity and final/current score
record. Corrected score history is represented separately by
`CanonicalResultVersion`, keyed by `(match_id, version_id)`. When multiple
availability versions exist, the builder selects the version visible at the
forecast cutoff and requires a matching score snapshot. It fails closed if the
visible version has no score snapshot or a supplied score snapshot has no
availability-ledger entry. For a single-version legacy ledger, the canonical
score remains supported for backward compatibility; supplying an explicit
score snapshot overrides it.

## Scope

This is an integration seam, not proof that the historical dataset is
point-in-time complete. The repository still needs source-backed availability
evidence for each historical result, provider adapters that preserve result
versions, and walk-forward orchestration that calls the builder in strict
mode. Score-version records must be populated from auditable source evidence;
they must not be reconstructed from the latest corrected score. Until those exist, a backtest must not be described as fully
availability-safe merely because this API is available.
