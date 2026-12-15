# Feature leakage and temporal integrity audit (TRAINING-08)

TRAINING-08 introduces a read-only, fail-closed check that each historical
feature was genuinely available at the prediction cutoff for its target match.

## Row contract

Each row in train, validation, and test includes:
- `target_match_id`
- timezone-aware `target_kickoff_utc`
- timezone-aware `prediction_cutoff_utc` (configurable field name)
- a non-empty `features` mapping

Each feature is an object containing `value` and, by default, a required
`available_at_utc`. Optional lineage timestamps are `source_event_time_utc`
and `ingested_at_utc`. Optional explicit lineage flags include
`depends_on_target_outcome` and `dependency_match_ids`.

## Checks

- Prediction cutoff must not occur after target kickoff.
- Feature availability and ingestion must be at or before the prediction
  cutoff; event time must also be at or before the cutoff and target kickoff.
- Features explicitly marked as depending on the target outcome are rejected.
- A feature dependency list containing its own target match ID is rejected.
- Train, validation, and test prediction-cutoff windows must be ordered and
  non-overlapping.
- Missing availability metadata fails closed by default. This is intentional:
  an event timestamp does not prove when the data became available to the
  forecasting system.

The module cannot infer hidden lineage or prove that provider timestamps are
truthful. Upstream ingestion must preserve reliable publication/availability
timestamps and dependency metadata. The audit does not inspect provider
licences, estimate model skill, or repair contaminated records.

No data is changed. A passing report is a temporal-integrity diagnostic only;
it does not authorize model training, evaluation, forecasting, or production.
