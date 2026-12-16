# Ledger-backed ingestion worker

## Responsibilities

`process_next_provider_run` claims one due item from
`ProviderIngestionLedger`, verifies the source against the explicit registry,
requires acquisition permission, and requires an adapter instance explicitly
injected for that exact source ID. It then calls the existing controlled
`import_registered_source` pipeline and completes the ledger run with
artifact paths and SHA-256 digests.

Each attempt writes to a separate directory:

`<output-root>/<source-id>/<run-id>/attempt-<attempt-number>/`

This avoids overwriting artifacts from a previous failed attempt. A worker
process can be run repeatedly by a managed job runner; this module does not
create a daemon or recurring schedule itself.

## Operational safeguards

- Unknown, disabled, or unconfigured sources fail closed.
- Adapter source identity must exactly match the queued source.
- The existing pipeline checks source provenance, rejects duplicate/conflicting
  fixture groups, writes a canonical snapshot, verifies its round trip, and
  writes a source/canonical digest manifest and quality reports.
- Ledger success is recorded only after the pipeline and digest calculation
  complete. Failures are bounded diagnostics in the retry ledger.
- Acquisition enablement does not grant model-training or commercial-use
  approval.

## Current limitations

This worker presently targets the repository's synchronous historical adapter
contract (for example, a canonical CSV import). It is not a live API client.
The adapter must be configured by the caller; credentials and provider terms
are not discovered or stored here.

The worker does not yet heartbeat during a long-running adapter call. Keep
adapter calls shorter than the configured lease, or wrap long-running provider
clients in a future heartbeat-aware worker before production activation.
There is no raw HTTP response archive, adaptive HTTP 429 handling, provider
endpoint quota enforcement, fixture-level incremental cursor, or versioned
result-correction feed in this change.

Do not enable a provider until its endpoint, current terms, permitted purpose,
authentication, minimum polling interval, and data coverage have been
independently reviewed and recorded in the source registry/deployment config.
