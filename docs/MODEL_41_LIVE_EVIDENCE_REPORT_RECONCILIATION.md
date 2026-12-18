# MODEL-41 — Live forecast-evidence report reconciliation

## Scope

MODEL-41 validates an exported MODEL-39 report using MODEL-40, then builds a
fresh report from the current SQLite audit and trace stores. It compares the
complete canonical report payload and digest to determine whether the export
still matches the current verified store state.

A structurally valid report may be stale after new audit events or forecast
traces are appended. Staleness is reported separately from report invalidity.

## Failure behavior

Invalid reports are rejected before store comparison. Store corruption,
cross-store inconsistencies and read failures return a failed reconciliation;
they are not treated as successful or silently repaired.

## Limitations and safeguards

This is a point-in-time comparison, not a database-wide lock held after the
function returns. It does not authenticate the report producer, provide an
external trusted timestamp, or protect against an attacker who controls both
the database and exported report. It is read-only and does not change
forecasts, outcomes, provider permissions, model promotion, deployment, or
wagering.
