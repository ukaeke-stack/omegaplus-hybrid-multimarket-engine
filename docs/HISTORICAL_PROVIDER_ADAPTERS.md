# Historical provider adapter contract

The engine now defines a provider-neutral `HistoricalMatchAdapter` protocol and a first `CanonicalCsvAdapter`. The CSV adapter reads a provider export that has already been normalized to the canonical match schema. It checks that every row's source ID matches the registered provider ID.

`import_registered_source` is the controlled ingestion entry point. It fails closed when a source is unknown or disabled, rejects empty/mixed-provenance datasets, and blocks duplicate fixture groups until they are reconciled. A successful import writes:

- `manifest.json`: source file SHA-256, source ID, ingestion timestamp, row count, date coverage and quality summary.
- `quality-report.json`: machine-readable dataset audit.
- `quality-report.md`: human-readable dataset audit.

## Adding a real network provider

A network adapter must be added only after selecting a provider and reviewing its API terms, historical depth, coverage, rate limits, stable fixture identifiers, score finality, timezone semantics, and permitted storage. Credentials must be supplied through runtime secrets and never committed. The adapter must normalize to canonical records and preserve the provider's retrieval timestamp. This repository currently has no verified live provider integration and no imported historical dataset.
