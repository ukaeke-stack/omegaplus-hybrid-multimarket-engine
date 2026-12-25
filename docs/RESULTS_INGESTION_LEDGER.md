# Completed-results ingestion run ledger

`ResultsIngestionRunLedger` stores append-only summaries for completed-results
imports. Each run has a caller-supplied unique ID, requested calendar date and
timezone, UTC start/completion timestamps, provider count, newly stored and
reused result counts, skipped non-final/unsettled count, quality-finding count,
and compact quota/report objects.

The ledger rejects updates and deletes with SQLite triggers, validates non-negative
integer counters, validates timezone-aware timestamps, and rejects completion
timestamps earlier than start timestamps. Duplicate run IDs are rejected by the
primary key rather than silently overwritten.

This is an audit primitive, not result verification. It does not authenticate
API-Football, reconcile independent sources, determine settlement truth, or prove
that a provider's history is complete. The completed-results import command can append one run summary and attach a read-only quality report. This is not proof of result truth or provider-history completeness. SQLite triggers are not tamper-proof against a database
owner and do not replace protected backups or external immutable storage.


## Timezone and quality-report scope

Completed-results imports request the supplied calendar date in an explicit IANA
timezone. The library and CLI default to `Africa/Lagos`; callers may override it.
The CLI exposes this as `--timezone`. The recorded `timezone_name` is the
timezone actually passed to the provider request, not a display-only label.

The attached result-quality report is cumulative: it audits **all persisted
canonical match observations** in the match store at the end of the import, not
only records fetched in the current run. Its report records this scope explicitly.
