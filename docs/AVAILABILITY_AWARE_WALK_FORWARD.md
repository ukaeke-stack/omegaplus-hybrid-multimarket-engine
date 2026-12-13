# Availability-aware walk-forward evaluation

## Strict mode

`generate_walk_forward_forecasts` and `run_validation_experiment` accept:
- `availability_ledger`: immutable, evidenced result-publication versions;
- `require_result_availability=True`: fail immediately if no ledger is supplied;
- `result_versions`: score snapshots keyed by `(match_id, version_id)`.

For a forecast at kickoff (T), a candidate historical fixture is eligible only when:
1. its kickoff is strictly earlier than (T);
2. an availability-ledger version for that match is evidenced at or before (T).

The ledger's `retrieved_at_utc` field records when the pipeline retrieved evidence. It is not a substitute for `result_available_at_utc`. This distinction matters for bulk historical imports: an old result imported today was not necessarily known to a model operating at the original match date.

When a match has multiple ledger versions, the latest version available by (T) is selected. A matching score snapshot is mandatory for multi-version matches. This prevents a later correction from changing the score that a historical forecast could have used.

## Compatibility mode

If no ledger is passed and strict mode is disabled, the legacy retrieval-time filter remains active for backwards compatibility. Such runs must not be described as strict availability-aware backtests.

## Evidence requirements and limitations

The code enforces supplied evidence; it does not manufacture it. A credible historical evaluation still needs source-backed publication timestamps or archived observations for each result version. Unknown availability is excluded in strict mode. Provider adapters and a real versioned historical dataset remain separate data-engineering work.

Strict mode controls which settled observations enter each forecast's history. It does not by itself establish model profitability, calibration, or generalization. Those require executed chronological experiments, sufficient independent samples, market-odds snapshots, and untouched final test periods.
