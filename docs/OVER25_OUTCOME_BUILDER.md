# Building held-out Over 2.5 outcomes

The build_historical_over25_outcomes function materializes evaluator labels
independently from forecast generation. It reads the latest observed revision
for the exact provider on each canonical fixture. Only a latest final revision
is accepted; a later provisional or void revision prevents an older final
score from being silently reused. Date-only fixtures are excluded because
chronological scoring requires a verified kickoff timestamp.

Each output carries the ledger revision's recorded_at_utc as
result_available_at_utc. The walk-forward evaluator can therefore construct
its historical baseline using only outcomes actually available before each
evaluation window began.

The builder does not select an authoritative provider across competing feeds,
validate licensing, or decide whether a result is suitable for a competition.
Provider reconciliation remains an explicit upstream gate.

Example flow:
1. Generate frozen forecasts from training fixtures and the result ledger.
2. Build outcomes independently with build_historical_over25_outcomes.
3. Pass outcome_build.outcomes and frozen forecasts to the evaluator.
4. Preserve outcome-build exclusion counts alongside the evaluation report.

Canonical score columns are never a fallback outcome label.
