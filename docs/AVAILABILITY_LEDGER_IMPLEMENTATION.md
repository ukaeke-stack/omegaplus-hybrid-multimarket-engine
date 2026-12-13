# Version-aware availability ledger implementation

The `omegaplus_engine.data.availability` module implements the provenance contract in
`RESULT_AVAILABILITY_PROVENANCE.md`.

## Data model

Each immutable ledger row identifies a fixture and a specific result version.
It stores the defensible availability instant, retrieval instant, optional
finalization instant, evidence method, evidence reference, and provider.

The supported evidence methods are explicit:

- `provider_timestamp`: provider's documented result-publication timestamp.
- `archived_observation`: timestamped archive evidence.
- `first_observed`: first observation by the collecting system; this is a
  conservative availability bound, not proof of the exact first-publication time.

No timestamp is inferred from kickoff or bulk-import time. Missing evidence
means no ledger row and therefore no strict historical availability claim.

## Cutoff selection

`version_visible_at` returns only the latest result version whose availability
instant is at or before the requested forecast cutoff. Corrections published
later cannot alter the version visible to an earlier forecast. Ambiguous
same-instant versions fail closed.

The caller must apply this selected version to labels and result-derived
features. Do not join the latest database row before applying the cutoff.

## Coverage

`audit_availability_coverage` reports covered and missing fixture IDs and
counts records by evidence method. Missing coverage is reported, not imputed.

## CSV

`write_availability_ledger` and `read_availability_ledger` provide a
deterministic, schema-checked UTF-8 interchange format. Evidence references
must point to retained provider documentation or archived source snapshots.
The module does not claim that a provider integration or real evidence corpus
already exists.

## Tests and remaining integration

The tests cover timezone validation, bulk-import separation, correction
cutoffs, ambiguity rejection, missing coverage, and CSV round trips.

Next integration work: attach the selected version to canonical match labels,
add provider-specific timestamp adapters backed by primary documentation, and
run a coverage audit on an actual licensed historical dataset before any
backtest is presented as credible.
