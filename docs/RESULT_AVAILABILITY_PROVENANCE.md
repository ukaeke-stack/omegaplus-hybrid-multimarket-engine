# Result Availability Provenance Contract

## Purpose

The walk-forward evaluator must not treat the time a record was imported into this database as proof of when the result became knowable to a forecaster. Bulk historical imports commonly arrive long after the underlying match. Using the import timestamp as the sole availability timestamp is conservative, but it can exclude valid historical training rows and makes the evaluation dependent on the import process.

This contract defines the provenance required before historical fixtures may enter a time-aware training set. It does not claim that any provider currently supplies this data.

## Required timestamps

Every fixture record must distinguish:

- `kickoff_at_utc`: scheduled or actual kickoff instant, normalized to UTC.
- `retrieved_at_utc`: instant this system successfully retrieved the source record. This is ingestion provenance only.
- `result_available_at_utc`: earliest defensible instant at which the settled result was publicly available to the forecasting system, normalized to UTC.
- `result_finalized_at_utc`: instant the source marked the result final, where the provider exposes it. This is not automatically interchangeable with public availability.
- `source_published_at_utc`: source publication/update time, when explicitly supplied and semantically documented.

All present timestamps must be timezone-aware. Naive timestamps must be rejected rather than interpreted using the machine's local timezone.

## Availability rules

1. A result may enter the historical information set for a forecast cutoff only when `result_available_at_utc <= forecast_cutoff_utc`.
2. `retrieved_at_utc` must never be substituted for `result_available_at_utc` without an explicit, documented source-specific rule.
3. If public availability cannot be established, mark it unknown. Do not infer it from kickoff, finalization, retrieval, neighboring fixtures, or competition schedules.
4. Unknown availability records are excluded from strict historical training and backtesting. They may be retained for non-temporal descriptive analysis, clearly segregated.
5. A later correction to a result must preserve source/version history. The evaluator must use only the version known at the forecast cutoff; current corrected scores must not leak backwards.
6. A match that is not settled by the cutoff must not contribute its result, derived labels, or result-dependent features.
7. Simultaneous target fixtures must not train one another. Existing same-window isolation remains mandatory.

## Suggested normalized record

```json
{
  "fixture_id": "provider-independent-stable-id",
  "kickoff_at_utc": "2026-01-01T15:00:00Z",
  "retrieved_at_utc": "2026-01-02T09:30:00Z",
  "result_available_at_utc": "2026-01-01T17:05:00Z",
  "result_finalized_at_utc": "2026-01-01T17:02:00Z",
  "source_published_at_utc": "2026-01-01T17:05:00Z",
  "availability_evidence": {
    "provider": "documented-provider-id",
    "source_record_id": "provider-record-id",
    "method": "provider_timestamp",
    "evidence_url": "https://example.invalid/record",
    "observed_at_utc": "2026-01-02T09:30:00Z"
  }
}
```

The example is illustrative only; it is not a real provider record or evidence URL.

## Evidence methods and trust

Allowed methods should be explicit and auditable, for example:

- `provider_timestamp`: provider exposes a documented publication or result-availability timestamp.
- `archived_observation`: a timestamped archived snapshot proves the result was visible by that instant.
- `first_observed`: this system recorded the first successful observation. This establishes an upper bound on availability, not necessarily the true first-publication instant.

Store the method and evidence reference with each value. Do not silently upgrade a first-observed upper bound into an exact publication time. Provider-specific semantics must be documented and tested before use.

## Ingestion and quality gates

The ingestion pipeline should:

- preserve raw provider timestamps and source identifiers;
- normalize valid instants to UTC without discarding original source values;
- reject malformed, timezone-naive, or impossible timestamp orderings;
- flag, rather than silently repair, availability before kickoff or availability after retrieval where the evidence method claims a directly observed publication time;
- detect conflicting provider versions and retain their provenance;
- report coverage by provider, competition, season, and evidence method;
- report the percentage of settled fixtures with known availability;
- keep unknown and inferred timestamps out of strict walk-forward evaluation.

A source-specific exception must be version-controlled, documented, and covered by tests.

## Required tests

- timezone-aware timestamps accepted; naive timestamps rejected;
- retrieval time does not become availability time by default;
- unknown availability is excluded from strict walk-forward history;
- records published after the forecast cutoff are excluded;
- source corrections made after the cutoff cannot alter historical features or labels;
- duplicate fixture versions are resolved by cutoff-visible provenance, not latest database row;
- simultaneous fixtures remain isolated;
- provider-specific timestamp semantics and invalid ordering cases are tested.

## Release gate

Historical walk-forward backtesting on bulk-imported data is not considered credible until:

1. the normalized schema stores result availability and version provenance;
2. at least one real provider's timestamp semantics are documented from primary provider evidence;
3. ingestion tests prove cutoff-correct version selection;
4. a coverage report quantifies missing/unknown availability;
5. the final test period remains untouched during feature and model selection.

Until these conditions pass, reports must label the backtest as unavailable or restricted. No accuracy, edge, or profitability claim may be made from data that fails this contract.
