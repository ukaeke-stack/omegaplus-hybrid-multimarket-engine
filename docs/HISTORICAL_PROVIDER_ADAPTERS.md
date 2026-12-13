# Historical provider adapter contract

The engine now defines a provider-neutral `HistoricalMatchAdapter` protocol and a first `CanonicalCsvAdapter`. The CSV adapter reads a provider export that has already been normalized to the canonical match schema. It checks that every row's source ID matches the registered provider ID.

`import_registered_source` is the controlled ingestion entry point. It fails closed when a source is unknown or disabled, rejects empty/mixed-provenance datasets, and blocks duplicate fixture groups until they are reconciled. A successful import writes:

- `manifest.json`: source file SHA-256, source ID, ingestion timestamp, row count, date coverage and quality summary.
- `quality-report.json`: machine-readable dataset audit.
- `quality-report.md`: human-readable dataset audit.

## Adding a real network provider

A network adapter must be added only after selecting a provider and reviewing its API terms, historical depth, coverage, rate limits, stable fixture identifiers, score finality, timezone semantics, and permitted storage. Credentials must be supplied through runtime secrets and never committed. The adapter must normalize to canonical records and preserve the provider's retrieval timestamp. This repository currently has no verified live provider integration and no imported historical dataset.


## Result-availability evidence sidecar

`AvailabilityCsvAdapter` loads the exact versioned CSV schema defined by
`read_availability_ledger`. It checks that every row names the adapter's
declared provider ID and that every evidence reference is an absolute HTTPS
URL. It rejects empty files and malformed ledger schemas.

This is a structural and provenance-consistency check, not proof that the
referenced page is authentic or that its timestamp is correct. Reviewers must
verify the referenced provider/archive evidence independently and preserve the
underlying capture, retrieval time, source identity, and file hash. The adapter
does not scrape remote pages, invent publication timestamps, infer availability
from bulk-import time, or enable any provider automatically.

Availability sidecars remain separate from canonical result imports. They are
joined by the exact `(match_id, version_id)` key during strict evaluation.


## Registered availability evidence ingestion

`import_registered_availability` is the controlled persistence path for an
availability sidecar. It requires the provider ID to exist in the source
registry and the source to be enabled. It writes a normalized ledger and a
manifest containing the original sidecar SHA-256, normalized ledger SHA-256,
row count, ingestion timestamp, provider identity, and evidence-method counts.

This is deliberately separate from canonical match ingestion. Registry
enablement is an operational permission, not a legal review or an authenticity
finding. The manifest proves which bytes were imported; it does not prove that
an archive URL is genuine, complete, or accurately timestamped. Those claims
still require independent evidence review.


The registered sidecar importer is exposed as `omegaplus-import-availability`:

```bash
omegaplus-import-availability \
  --source-id archive-demo \
  --input result-availability.csv \
  --registry config/data-sources.json \
  --output artifacts/availability
```

The source must already be registered and enabled. This command does not fetch
or scrape archive URLs; it imports a reviewed evidence ledger supplied by the
operator.
