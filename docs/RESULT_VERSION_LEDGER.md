# Immutable result-version ledger

## Why this is separate from the canonical match row

A match can have a provisional score, a final score, and a later correction.
Overwriting one score destroys the ability to reproduce what the engine knew
at an earlier prediction cutoff. Canonical fixture identity and result history
therefore remain separate records.

## Contract

`omegaplus_engine.data.result_versions.ResultVersion` is an immutable,
content-addressed provider revision. Each row records:

- canonical `match_id`, provider `source`, and provider result identifier;
- result status (`provisional`, `final`, or `void`);
- score, or no score for a void result;
- `recorded_at_utc`: when this engine first captured the revision;
- optional provider-claimed update timestamp, source URL, licence, and the
  prior revision it supersedes.

The revision ID is a SHA-256 digest of the complete immutable record. Re-importing
an identical revision is idempotent; changing its score or provenance creates a
different ID.

## As-of semantics

`result_as_of(..., as_of_utc=...)` returns the latest revision for one
match/provider whose engine-recorded timestamp is at or before the cutoff.
It intentionally does not use a provider-claimed update timestamp to move
knowledge backwards in time. A backfilled correction therefore cannot leak
into an earlier historical prediction evaluation.

Provider streams are queried independently. The ledger does not decide which
provider is authoritative; cross-provider reconciliation remains a separate,
reviewed operation. Equal latest observation timestamps are treated as
ambiguous rather than silently tie-broken.

## Validation boundary

The ledger validates revision links, source/match consistency, chronology,
timestamps, and score/status combinations. It does not assert that a provider
is accurate, licensed for model training, or authoritative. It is not evidence
of historical dataset coverage. No third-party match data is included.
